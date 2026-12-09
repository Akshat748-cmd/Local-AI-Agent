"""FastAPI application entrypoint."""

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.router import api_router
from app.config import Settings, get_settings
from app.core.backup_scheduler import BackupScheduler
from app.core.business_profile_store import BusinessProfileStore
from app.core.chat_store import ChatStore
from app.core.crawl_manager import CrawlManager
from app.core.executor import ToolExecutor
from app.core.logging import configure_logging, get_logger
from app.core.planner import AgentPlanner
from app.core.project_store import ProjectStore
from app.core.task_manager import TaskManager
from app.core.website_analyzer import WebsiteAnalyzerService
from app.core.website_crawler import (
    CRAWLER_MAX_RESPONSE_BYTES,
    CRAWLER_READ_TIMEOUT_SECONDS,
    WebsiteCrawler,
)
from app.core.website_store import WebsiteAnalysisStore
from app.database.engine import DatabaseManager
from app.llm import OllamaClient
from app.tools.notes_tools import NotesTools
from app.tools.web_fetch import WebPageFetcher
from app.tools.workspace_tools import WorkspaceTools


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Run startup recovery, emit structured logs, and dispose DB pool cleanly."""
    settings: Settings = app.state.settings
    task_manager: TaskManager = app.state.task_manager
    website_store: WebsiteAnalysisStore = app.state.website_store
    crawl_manager: CrawlManager = app.state.crawl_manager
    backup_scheduler: BackupScheduler = app.state.backup_scheduler
    db: DatabaseManager = app.state.db
    logger = get_logger("app.lifecycle")

    recovered = task_manager.recover_interrupted_tasks()
    recovered_crawls = website_store.recover_interrupted_crawls()
    backup_scheduler.start_background_scheduler()
    logger.info(
        "Backend application starting",
        extra={
            "app_name": settings.app_name,
            "version": settings.app_version,
            "environment": settings.app_env,
            "host": settings.backend_host,
            "port": settings.backend_port,
            "ollama_model": settings.ollama_model,
            "database_path": str(db.database_path) if db.database_path else ":memory:",
            "recovered_interrupted_tasks": recovered,
            "recovered_interrupted_crawls": recovered_crawls,
        },
    )
    try:
        yield
    finally:
        logger.info("Backend application shutting down")
        await backup_scheduler.stop_background_scheduler()
        await crawl_manager.shutdown()
        db.dispose()


def create_app(
    settings: Settings | None = None,
    ollama_client: OllamaClient | None = None,
    task_manager: TaskManager | None = None,
    web_fetcher: WebPageFetcher | None = None,
    db_manager: DatabaseManager | None = None,
    workspace_tools: WorkspaceTools | None = None,
    notes_tools: NotesTools | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    if task_manager is not None:
        resolved_task_manager = task_manager
        resolved_db = db_manager or task_manager.db
    else:
        resolved_db = db_manager or DatabaseManager(
            resolved_settings.resolve_database_path(),
            busy_timeout_ms=resolved_settings.sqlite_busy_timeout_ms,
        )
        resolved_task_manager = TaskManager(resolved_db)

    resolved_chat_store = ChatStore(resolved_db)
    resolved_ollama = ollama_client or OllamaClient(
        base_url=resolved_settings.ollama_base_url,
        model=resolved_settings.ollama_model,
        connect_timeout_seconds=resolved_settings.ollama_connect_timeout_seconds,
        response_timeout_seconds=resolved_settings.ollama_response_timeout_seconds,
    )
    resolved_planner = AgentPlanner(resolved_ollama)
    resolved_web_fetcher = web_fetcher or WebPageFetcher()
    resolved_workspace_tools = workspace_tools or WorkspaceTools(
        resolved_settings.workspace_root,
        max_list_entries=resolved_settings.workspace_list_max_entries,
        max_read_bytes=resolved_settings.workspace_read_max_bytes,
    )
    resolved_notes_tools = notes_tools or NotesTools(
        resolved_settings.workspace_root,
        notes_subdir=resolved_settings.notes_subdir,
        max_note_bytes=resolved_settings.notes_max_bytes,
    )
    resolved_executor = ToolExecutor(
        resolved_task_manager,
        resolved_web_fetcher,
        workspace_tools=resolved_workspace_tools,
        notes_tools=resolved_notes_tools,
    )

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.db = resolved_db
    app.state.task_manager = resolved_task_manager
    app.state.chat_store = resolved_chat_store
    app.state.ollama_client = resolved_ollama
    app.state.planner = resolved_planner
    app.state.web_fetcher = resolved_web_fetcher
    app.state.workspace_tools = resolved_workspace_tools
    app.state.notes_tools = resolved_notes_tools
    app.state.executor = resolved_executor
    resolved_website_store = WebsiteAnalysisStore(resolved_db)
    resolved_project_store = ProjectStore(resolved_db)
    resolved_crawler_fetcher = web_fetcher or WebPageFetcher(
        max_response_bytes=CRAWLER_MAX_RESPONSE_BYTES,
        read_timeout_seconds=CRAWLER_READ_TIMEOUT_SECONDS,
    )
    resolved_website_crawler = WebsiteCrawler(
        website_store=resolved_website_store,
        project_store=resolved_project_store,
        web_fetcher=resolved_crawler_fetcher,
    )
    resolved_crawl_manager = CrawlManager(
        website_store=resolved_website_store,
        project_store=resolved_project_store,
        crawler=resolved_website_crawler,
    )

    app.state.website_store = resolved_website_store
    app.state.business_profile_store = BusinessProfileStore(resolved_db)
    app.state.project_store = resolved_project_store
    app.state.website_crawler = resolved_website_crawler
    app.state.crawl_manager = resolved_crawl_manager
    app.state.backup_scheduler = BackupScheduler(resolved_db, resolved_settings)
    app.state.website_analyzer = WebsiteAnalyzerService(resolved_ollama)

    @app.middleware("http")
    async def limit_request_body_size(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        max_bytes = resolved_settings.max_request_body_bytes
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > max_bytes:
                    return JSONResponse(
                        status_code=413,
                        content={"detail": f"Request body exceeds {max_bytes} bytes limit."},
                    )
            except ValueError:
                return JSONResponse(
                    status_code=400,
                    content={"detail": "Invalid Content-Length header."},
                )

        if request.method in {"POST", "PUT", "PATCH"}:
            body = await request.body()
            if len(body) > max_bytes:
                return JSONResponse(
                    status_code=413,
                    content={"detail": f"Request body exceeds {max_bytes} bytes limit."},
                )

        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept"],
    )

    app.include_router(api_router)
    return app


app = create_app()
