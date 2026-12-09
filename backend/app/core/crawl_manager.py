"""In-memory background crawl task registry backed by SQLite crawl_sessions."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import RLock

from app.core.logging import get_logger
from app.core.project_store import ProjectStore
from app.core.website_crawler import WebsiteCrawler
from app.core.website_store import WebsiteAnalysisStore
from app.schemas.crawls import CrawlMode, CrawlSessionDetail

logger = get_logger(__name__)


class CrawlManagerError(Exception):
    """Error raised for invalid crawl lifecycle requests."""

    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class _ActiveCrawlJob:
    crawl_id: str
    task: asyncio.Task[CrawlSessionDetail]
    cancel_event: asyncio.Event


class CrawlManager:
    """Coordinates background website crawl asyncio tasks with per-project concurrency lock."""

    def __init__(
        self,
        *,
        website_store: WebsiteAnalysisStore,
        project_store: ProjectStore,
        crawler: WebsiteCrawler,
    ) -> None:
        self._website_store = website_store
        self._project_store = project_store
        self._crawler = crawler
        self._lock = RLock()
        self._active_jobs: dict[str, _ActiveCrawlJob] = {}

    async def start_crawl(
        self,
        project_id: str,
        *,
        max_pages: int = 25,
        max_depth: int = 3,
        mode: CrawlMode = "full",
    ) -> CrawlSessionDetail:
        """Validate project state, enforce one active crawl per project, and launch background task."""
        project = self._project_store.get_project(project_id)
        if project is None:
            raise CrawlManagerError(
                f"Project '{project_id}' was not found.",
                status_code=404,
            )
        if project.status != "active":
            raise CrawlManagerError(
                "Cannot crawl an archived project.",
                status_code=409,
            )

        with self._lock:
            existing = self._active_jobs.get(project_id)
            if existing is not None and not existing.task.done():
                raise CrawlManagerError(
                    f"A crawl is already running for project '{project_id}'.",
                    status_code=409,
                )
            if self._website_store.has_active_crawl(project_id):
                raise CrawlManagerError(
                    f"A crawl is already queued or running for project '{project_id}'.",
                    status_code=409,
                )

            initial_concurrency = 8 if getattr(project, "is_own_site", False) else 3
            created = self._website_store.create_crawl_session(
                task_id=None,
                project_id=project_id,
                seed_url=project.website_url,
                root_domain=project.root_domain,
                max_pages=max_pages,
                max_depth=max_depth,
                crawl_mode=mode,
                current_concurrency=initial_concurrency,
                use_sitemap=True,
                status="queued",
            )
            cancel_event = asyncio.Event()
            task = asyncio.create_task(
                self._run_job(
                    crawl_id=created.crawl_id,
                    project_id=project_id,
                    max_pages=max_pages,
                    max_depth=max_depth,
                    mode=mode,
                    cancel_event=cancel_event,
                )
            )
            self._active_jobs[project_id] = _ActiveCrawlJob(
                crawl_id=created.crawl_id,
                task=task,
                cancel_event=cancel_event,
            )

        detail = self._website_store.get_project_crawl_session(
            project_id, created.crawl_id
        )
        if detail is None:
            raise CrawlManagerError("Failed to load created crawl session.", status_code=500)
        return detail

    async def _run_job(
        self,
        *,
        crawl_id: str,
        project_id: str,
        max_pages: int,
        max_depth: int,
        mode: CrawlMode = "full",
        cancel_event: asyncio.Event,
    ) -> CrawlSessionDetail:
        try:
            return await self._crawler.run_crawl(
                crawl_id=crawl_id,
                project_id=project_id,
                max_pages=max_pages,
                max_depth=max_depth,
                mode=mode,
                cancel_event=cancel_event,
            )
        finally:
            with self._lock:
                active = self._active_jobs.get(project_id)
                if active is not None and active.crawl_id == crawl_id:
                    self._active_jobs.pop(project_id, None)

    async def cancel_crawl(self, project_id: str, crawl_id: str) -> CrawlSessionDetail:
        """Signal cancellation on an active crawl and update persisted status."""
        existing = self._website_store.get_project_crawl_session(project_id, crawl_id)
        if existing is None:
            raise CrawlManagerError(
                f"Crawl '{crawl_id}' was not found for project '{project_id}'.",
                status_code=404,
            )

        with self._lock:
            active = self._active_jobs.get(project_id)
            if active is not None and active.crawl_id == crawl_id:
                active.cancel_event.set()
                if existing.status in {"queued", "running"}:
                    self._website_store.update_crawl_session(
                        crawl_id,
                        status="cancelled",
                        error="Crawl cancelled by user.",
                        completed_at=datetime.now(timezone.utc),
                    )
            elif existing.status in {"queued", "running", "RUNNING"}:
                self._website_store.update_crawl_session(
                    crawl_id,
                    status="cancelled",
                    error="Crawl cancelled by user.",
                    completed_at=datetime.now(timezone.utc),
                )

        updated = self._website_store.get_project_crawl_session(project_id, crawl_id)
        if updated is None:
            raise CrawlManagerError(
                f"Crawl '{crawl_id}' was not found.",
                status_code=404,
            )
        return updated

    def get_active_task(self, project_id: str) -> asyncio.Task[CrawlSessionDetail] | None:
        """Return currently running asyncio.Task for project_id if present."""
        with self._lock:
            job = self._active_jobs.get(project_id)
            return job.task if job is not None else None

    async def shutdown(self) -> None:
        """Cancel any active crawl tasks cleanly during application shutdown."""
        with self._lock:
            jobs = list(self._active_jobs.values())
        for job in jobs:
            job.cancel_event.set()
            if not job.task.done():
                job.task.cancel()
        if jobs:
            await asyncio.gather(*(job.task for job in jobs), return_exceptions=True)
        with self._lock:
            self._active_jobs.clear()
