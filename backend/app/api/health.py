"""Health and comprehensive system status endpoints."""

from datetime import datetime, timezone
import os

from fastapi import APIRouter, Request
from sqlalchemy import text

from app.config import Settings
from app.core.logging import get_logger
from app.database.engine import DatabaseManager
from app.llm import OllamaClient
from app.schemas.health import (
    BackendStatusInfo,
    DatabaseStatusInfo,
    HealthResponse,
    OllamaStatusInfo,
    SystemStatusResponse,
    WorkspaceStatusInfo,
)
from app.tools.workspace_tools import WorkspaceTools

router = APIRouter(tags=["health"])
logger = get_logger(__name__)


@router.get("/health", response_model=HealthResponse)
def get_health(request: Request) -> HealthResponse:
    """Return application liveness status."""
    settings: Settings = request.app.state.settings
    logger.debug("Health check requested", extra={"app_env": settings.app_env})
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        timestamp=datetime.now(timezone.utc),
    )


@router.get("/system/status", response_model=SystemStatusResponse)
async def get_system_status(request: Request) -> SystemStatusResponse:
    """Return live checked status for Backend, Ollama, SQLite, and Workspace."""
    settings: Settings = request.app.state.settings
    ollama_client: OllamaClient = request.app.state.ollama_client
    db: DatabaseManager = request.app.state.db
    workspace_tools: WorkspaceTools = request.app.state.workspace_tools

    ollama_res = await ollama_client.check_status()

    db_path_str = str(db.database_path) if db.database_path else ":memory:"
    try:
        with db.session_scope() as session:
            session.execute(text("SELECT 1"))
            fk_val = session.execute(text("PRAGMA foreign_keys")).scalar()
            mode_val = session.execute(text("PRAGMA journal_mode")).scalar()
        db_info = DatabaseStatusInfo(
            status="ok",
            path=db_path_str,
            wal_mode=str(mode_val).lower() == "wal",
            foreign_keys=fk_val == 1,
            detail="SQLite database connected and operational.",
        )
    except Exception as exc:
        db_info = DatabaseStatusInfo(
            status="error",
            path=db_path_str,
            wal_mode=False,
            foreign_keys=False,
            detail=f"SQLite health check failed: {type(exc).__name__}",
        )

    ws_root = workspace_tools.workspace_root
    if not ws_root.exists() or not ws_root.is_dir():
        workspace_info = WorkspaceStatusInfo(
            status="unavailable",
            workspace_root=str(ws_root),
            notes_subdir=settings.notes_subdir,
            detail="Configured workspace directory does not exist.",
        )
    else:
        try:
            with os.scandir(ws_root) as it:
                next(it, None)
            workspace_info = WorkspaceStatusInfo(
                status="ok",
                workspace_root=str(ws_root),
                notes_subdir=settings.notes_subdir,
                detail="Scoped workspace directory is accessible.",
            )
        except OSError as exc:
            workspace_info = WorkspaceStatusInfo(
                status="error",
                workspace_root=str(ws_root),
                notes_subdir=settings.notes_subdir,
                detail=f"Workspace directory unreadable: {type(exc).__name__}",
            )

    return SystemStatusResponse(
        backend=BackendStatusInfo(
            status="ok",
            app_name=settings.app_name,
            version=settings.app_version,
            environment=settings.app_env,
            host=settings.backend_host,
            port=settings.backend_port,
        ),
        ollama=OllamaStatusInfo(
            reachable=ollama_res.reachable,
            model=ollama_res.model,
            model_available=ollama_res.model_available,
            status=ollama_res.status,  # type: ignore[arg-type]
            detail=ollama_res.detail,
        ),
        database=db_info,
        workspace=workspace_info,
        timestamp=datetime.now(timezone.utc),
    )
