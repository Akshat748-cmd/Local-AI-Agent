"""FastAPI routes for isolated Microsoft Edge Bing Ranking Checker (automatic and manual fallback)."""

import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from app.config import AppConfig
from app.core.evidence_store import SAFE_ID_RE, SAFE_PNG_NAME_RE
from app.core.ranking_engine import RankingValidationError, calculate_ranking
from app.core.run_manager import AutoRankRunManager, ConcurrentRunError
from app.core.url_normalizer import UrlNormalizationError
from app.schemas.ranking import (
    AutoRankCheckRequest,
    AutoRankRunStatus,
    HealthResponse,
    RankCheckRequest,
    RankCheckResponse,
)

logger = logging.getLogger("google_ranking_checker.api")
router = APIRouter(prefix="/api", tags=["rank-checker"])


@router.get("/health", response_model=HealthResponse)
def get_health(request: Request) -> HealthResponse:
    """Return service readiness and fixed Jaipur, Rajasthan, India scope."""
    cfg: AppConfig = request.app.state.config
    return HealthResponse(
        status="ok",
        service="google-ranking-checker",
        fixed_location=cfg.fixed_location,  # type: ignore[arg-type]
    )


@router.post("/rank-check", response_model=RankCheckResponse)
def check_ranking(payload: RankCheckRequest) -> RankCheckResponse:
    """Calculate organic ranking position deterministically from supplied pages."""
    try:
        result = calculate_ranking(payload)
    except (UrlNormalizationError, RankingValidationError) as exc:
        logger.warning("Rank check validation failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    logger.info(
        "Rank check evaluated (status=%s matched=%s pages=%d urls=%d)",
        result.status,
        result.matched,
        result.total_pages_submitted,
        result.total_urls_evaluated,
    )
    return result


@router.post("/auto-rank-checks", response_model=AutoRankRunStatus, status_code=202)
def start_auto_rank_check(
    payload: AutoRankCheckRequest, request: Request
) -> AutoRankRunStatus:
    """Start an asynchronous local Microsoft Edge Bing organic ranking run."""
    manager: AutoRankRunManager = request.app.state.run_manager
    try:
        status = manager.start_run(payload)
    except UrlNormalizationError as exc:
        logger.warning("Auto rank start validation failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ConcurrentRunError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    logger.info(
        "Started automatic browser ranking run (run_id=%s browser=%s max_pages=%d)",
        status.run_id,
        status.browser_name,
        status.max_pages,
    )
    return status


@router.get("/auto-rank-checks/{run_id}", response_model=AutoRankRunStatus)
def get_auto_rank_check_status(run_id: str, request: Request) -> AutoRankRunStatus:
    """Poll real-time progress, ranking result, or block state of an active run."""
    if not SAFE_ID_RE.match(run_id):
        raise HTTPException(status_code=400, detail="Invalid run_id format.")
    manager: AutoRankRunManager = request.app.state.run_manager
    status = manager.get_run(run_id)
    if status is None:
        raise HTTPException(status_code=404, detail="Ranking run not found.")
    return status


@router.post("/auto-rank-checks/{run_id}/cancel", response_model=AutoRankRunStatus)
def cancel_auto_rank_check(run_id: str, request: Request) -> AutoRankRunStatus:
    """Cancel an active automatic Microsoft Edge Bing ranking run cleanly."""
    if not SAFE_ID_RE.match(run_id):
        raise HTTPException(status_code=400, detail="Invalid run_id format.")
    manager: AutoRankRunManager = request.app.state.run_manager
    status = manager.cancel_run(run_id)
    if status is None:
        raise HTTPException(status_code=404, detail="Ranking run not found.")
    logger.info("Cancellation requested for run_id=%s", run_id)
    return status


@router.get("/auto-rank-checks/{run_id}/screenshots/{filename}")
def get_auto_rank_screenshot(run_id: str, filename: str, request: Request) -> FileResponse:
    """Serve a locally captured Google SERP PNG screenshot safely inside reports root."""
    if not SAFE_ID_RE.match(run_id):
        raise HTTPException(status_code=400, detail="Invalid run_id format.")
    if not SAFE_PNG_NAME_RE.match(filename):
        raise HTTPException(status_code=400, detail="Invalid screenshot filename.")

    manager: AutoRankRunManager = request.app.state.run_manager
    file_path = manager.get_screenshot_path(run_id, filename)
    if file_path is None:
        raise HTTPException(status_code=404, detail="Screenshot not found.")
    return FileResponse(path=str(file_path), media_type="image/png", filename=filename)
