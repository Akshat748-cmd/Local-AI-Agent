"""Project-scoped multi-page website crawl API routes."""

from fastapi import APIRouter, HTTPException, Query, Request, status

from app.core.crawl_manager import CrawlManager, CrawlManagerError
from app.core.project_store import ProjectStore
from app.core.website_store import WebsiteAnalysisStore
from app.schemas.crawls import (
    CrawlPageDetail,
    CrawlPageListResponse,
    CrawlPageStatus,
    CrawlSessionDetail,
    CrawlSessionListResponse,
    CrawlStartRequest,
)

router = APIRouter(prefix="/projects/{project_id}", tags=["crawls"])


def _require_project(request: Request, project_id: str) -> None:
    project_store: ProjectStore = request.app.state.project_store
    if project_store.get_project(project_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' was not found.",
        )


@router.post(
    "/crawls",
    response_model=CrawlSessionDetail,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_project_crawl(
    project_id: str,
    request: Request,
    payload: CrawlStartRequest | None = None,
) -> CrawlSessionDetail:
    """Start a background multi-page website crawl for an active project."""
    crawl_manager: CrawlManager = request.app.state.crawl_manager
    req = payload or CrawlStartRequest()
    try:
        return await crawl_manager.start_crawl(
            project_id,
            max_pages=req.max_pages,
            max_depth=req.max_depth,
            mode=req.mode,
        )
    except CrawlManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/crawls", response_model=CrawlSessionListResponse)
def list_project_crawls(
    project_id: str,
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
) -> CrawlSessionListResponse:
    """List crawl sessions belonging to project_id newest first."""
    _require_project(request, project_id)
    website_store: WebsiteAnalysisStore = request.app.state.website_store
    return CrawlSessionListResponse(
        crawls=website_store.list_project_crawl_sessions(project_id, limit=limit)
    )


@router.get("/crawls/{crawl_id}", response_model=CrawlSessionDetail)
def get_project_crawl(
    project_id: str,
    crawl_id: str,
    request: Request,
) -> CrawlSessionDetail:
    """Retrieve a single crawl session strictly scoped to project_id."""
    _require_project(request, project_id)
    website_store: WebsiteAnalysisStore = request.app.state.website_store
    detail = website_store.get_project_crawl_session(project_id, crawl_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Crawl '{crawl_id}' was not found for project '{project_id}'.",
        )
    return detail


@router.post("/crawls/{crawl_id}/cancel", response_model=CrawlSessionDetail)
async def cancel_project_crawl(
    project_id: str,
    crawl_id: str,
    request: Request,
) -> CrawlSessionDetail:
    """Request cancellation of a running or queued crawl session."""
    crawl_manager: CrawlManager = request.app.state.crawl_manager
    try:
        return await crawl_manager.cancel_crawl(project_id, crawl_id)
    except CrawlManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/crawls/{crawl_id}/pages", response_model=CrawlPageListResponse)
def list_project_crawl_pages(
    project_id: str,
    crawl_id: str,
    request: Request,
    page_status: CrawlPageStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> CrawlPageListResponse:
    """List crawled pages for a project's crawl session (omitting full page_text)."""
    _require_project(request, project_id)
    website_store: WebsiteAnalysisStore = request.app.state.website_store
    result = website_store.list_project_crawl_pages(
        project_id,
        crawl_id,
        status=page_status,
        limit=limit,
        offset=offset,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Crawl '{crawl_id}' was not found for project '{project_id}'.",
        )
    pages, total = result
    return CrawlPageListResponse(pages=pages, total=total)


@router.get("/pages/{page_id}", response_model=CrawlPageDetail)
def get_project_crawled_page(
    project_id: str,
    page_id: str,
    request: Request,
) -> CrawlPageDetail:
    """Retrieve full page detail (including page_text and extracted data) scoped to project_id."""
    _require_project(request, project_id)
    website_store: WebsiteAnalysisStore = request.app.state.website_store
    page = website_store.get_project_crawled_page(project_id, page_id)
    if page is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Page '{page_id}' was not found for project '{project_id}'.",
        )
    return page
