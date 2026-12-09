"""SQLite persistence store for Website Intelligence reports, crawls, pages, and findings."""

from datetime import datetime, timezone
import json
from threading import RLock
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select, text

from app.core.logging import get_logger
from app.core.website_analyzer import WebsiteAnalysisOutcome
from app.database.engine import DatabaseManager
from app.database.models import (
    CrawledPageModel,
    CrawlSessionModel,
    WebsiteAnalysisModel,
    WebsiteFindingModel,
)
from app.schemas.crawls import (
    CrawlPageDetail,
    CrawlPageListItem,
    CrawlSessionDetail,
    CrawlSiteSummary,
    CrawlTimings,
)
from app.schemas.website import (
    AiAnalysisStatus,
    AnalysisScope,
    ConfidenceLevel,
    CrawledPageRecord,
    CrawlSessionRecord,
    CrawlSessionStatus,
    DiscoverySource,
    ExtractionCompleteness,
    FindingBasis,
    PageFetchStatus,
    WebsiteAiAnalysis,
    WebsiteAnalysisReport,
    WebsiteAnalysisSummaryItem,
    WebsiteFindingCreate,
    WebsiteFindingRecord,
    WebsiteSeoMetrics,
)
from app.tools.web_fetch import WebFetchResult

logger = get_logger(__name__)


class WebsiteAnalysisStore:
    """Stores and retrieves website analyses, crawl sessions, crawled pages, and findings."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db
        self._lock = RLock()

    def save_report(
        self,
        *,
        task_id: str,
        extracted: WebFetchResult,
        outcome: WebsiteAnalysisOutcome,
        project_id: str | None = None,
        crawl_id: str | None = None,
        business_profile_id: str | None = None,
        analysis_scope: AnalysisScope = "single_page",
    ) -> WebsiteAnalysisReport:
        """Persist a new WebsiteAnalysisReport record and return the validated schema."""
        now = datetime.now(timezone.utc)
        analysis_id = uuid4().hex

        extracted_json = json.dumps(extracted.model_dump(mode="json"), separators=(",", ":"))
        seo_json = json.dumps(outcome.seo_metrics.model_dump(mode="json"), separators=(",", ":"))
        ai_json = (
            json.dumps(outcome.ai_analysis.model_dump(mode="json"), separators=(",", ":"))
            if outcome.ai_analysis is not None
            else None
        )

        with self._lock, self._db.session_scope() as session:
            row = WebsiteAnalysisModel(
                analysis_id=analysis_id,
                task_id=task_id,
                project_id=project_id,
                crawl_id=crawl_id,
                business_profile_id=business_profile_id,
                analysis_scope=analysis_scope,
                requested_url=extracted.requested_url[:2048],
                final_url=extracted.final_url[:2048],
                http_status=extracted.http_status,
                model_used=outcome.model_used[:128],
                extraction_completeness=outcome.extraction_completeness,
                ai_analysis_status=outcome.ai_analysis_status,
                ai_error=outcome.ai_error,
                analysis_partial=outcome.analysis_partial,
                truncation_disclosure=outcome.truncation_disclosure,
                extracted_data_json=extracted_json,
                seo_metrics_json=seo_json,
                ai_analysis_json=ai_json,
                created_at=now,
            )
            session.add(row)

        return WebsiteAnalysisReport(
            analysis_id=analysis_id,
            task_id=task_id,
            project_id=project_id,
            crawl_id=crawl_id,
            business_profile_id=business_profile_id,
            analysis_scope=analysis_scope,
            requested_url=extracted.requested_url,
            final_url=extracted.final_url,
            http_status=extracted.http_status,
            model_used=outcome.model_used,
            extraction_completeness=outcome.extraction_completeness,
            ai_analysis_status=outcome.ai_analysis_status,
            ai_error=outcome.ai_error,
            analysis_partial=outcome.analysis_partial,
            truncation_disclosure=outcome.truncation_disclosure,
            extracted_data=extracted,
            seo_metrics=outcome.seo_metrics,
            ai_analysis=outcome.ai_analysis,
            created_at=now,
        )

    def list_analyses(
        self,
        *,
        project_id: str | None = None,
        limit: int = 50,
    ) -> list[WebsiteAnalysisSummaryItem]:
        """List saved Website Intelligence analyses newest-first."""
        with self._lock, self._db.session_scope() as session:
            stmt = select(WebsiteAnalysisModel)
            if project_id is not None:
                stmt = stmt.where(WebsiteAnalysisModel.project_id == project_id)
            rows = session.scalars(
                stmt.order_by(WebsiteAnalysisModel.created_at.desc()).limit(limit)
            ).all()
            items: list[WebsiteAnalysisSummaryItem] = []
            for row in rows:
                try:
                    extracted_obj = json.loads(row.extracted_data_json)
                    page_title = (
                        extracted_obj.get("page_title")
                        if isinstance(extracted_obj, dict)
                        else None
                    )
                except ValueError:
                    page_title = None
                scope: AnalysisScope = (
                    "multi_page"
                    if row.analysis_scope == "multi_page"
                    else "single_page"
                )
                items.append(
                    WebsiteAnalysisSummaryItem(
                        analysis_id=row.analysis_id,
                        task_id=row.task_id,
                        project_id=row.project_id,
                        crawl_id=row.crawl_id,
                        business_profile_id=row.business_profile_id,
                        analysis_scope=scope,
                        requested_url=row.requested_url,
                        final_url=row.final_url,
                        http_status=row.http_status,
                        page_title=page_title,
                        model_used=row.model_used,
                        extraction_completeness=row.extraction_completeness,  # type: ignore[arg-type]
                        ai_analysis_status=row.ai_analysis_status,  # type: ignore[arg-type]
                        analysis_partial=row.analysis_partial,
                        created_at=row.created_at,
                    )
                )
            return items

    def get_analysis(self, analysis_id: str) -> WebsiteAnalysisReport | None:
        """Load a complete saved report by analysis_id."""
        with self._lock, self._db.session_scope() as session:
            row = session.get(WebsiteAnalysisModel, analysis_id)
            if row is None:
                return None
            return self._row_to_report(row)

    def get_by_task(self, task_id: str) -> WebsiteAnalysisReport | None:
        """Load the latest saved report associated with task_id."""
        with self._lock, self._db.session_scope() as session:
            row = session.scalar(
                select(WebsiteAnalysisModel)
                .where(WebsiteAnalysisModel.task_id == task_id)
                .order_by(WebsiteAnalysisModel.created_at.desc())
            )
            if row is None:
                return None
            return self._row_to_report(row)

    def create_crawl_session(
        self,
        *,
        task_id: str | None = None,
        seed_url: str,
        root_domain: str,
        project_id: str | None = None,
        max_pages: int = 10,
        max_depth: int = 2,
        crawl_mode: str = "full",
        current_concurrency: int = 1,
        use_sitemap: bool = True,
        status: CrawlSessionStatus = "RUNNING",
    ) -> CrawlSessionRecord:
        """Create and persist a new CrawlSession record."""
        now = datetime.now(timezone.utc)
        crawl_id = uuid4().hex
        with self._lock, self._db.session_scope() as session:
            row = CrawlSessionModel(
                crawl_id=crawl_id,
                task_id=task_id,
                project_id=project_id,
                seed_url=seed_url[:2048],
                root_domain=root_domain.strip().lower()[:255],
                status=status,
                max_pages=max_pages,
                max_depth=max_depth,
                crawl_mode=crawl_mode,
                current_concurrency=current_concurrency,
                use_sitemap=use_sitemap,
                sitemap_found=False,
                urls_discovered=0,
                pages_crawled=0,
                pages_failed=0,
                pages_skipped=0,
                pages_unchanged=0,
                total_bytes_fetched=0,
                summary_json=None,
                timings_json=None,
                error=None,
                started_at=now,
                completed_at=None,
            )
            session.add(row)
            session.flush()
            return self._crawl_row_to_record(row)

    def update_crawl_session(
        self,
        crawl_id: str,
        *,
        status: CrawlSessionStatus | None = None,
        current_concurrency: int | None = None,
        sitemap_found: bool | None = None,
        urls_discovered: int | None = None,
        pages_crawled: int | None = None,
        pages_failed: int | None = None,
        pages_skipped: int | None = None,
        pages_unchanged: int | None = None,
        total_bytes_fetched: int | None = None,
        summary: dict[str, Any] | None = None,
        timings: dict[str, Any] | None = None,
        error: str | None = None,
        completed_at: datetime | None = None,
    ) -> CrawlSessionRecord:
        """Update counters/status on an existing CrawlSession."""
        with self._lock, self._db.session_scope() as session:
            row = session.get(CrawlSessionModel, crawl_id)
            if row is None:
                raise KeyError(f"CrawlSession '{crawl_id}' was not found.")
            if status is not None:
                row.status = status
            if current_concurrency is not None:
                row.current_concurrency = current_concurrency
            if sitemap_found is not None:
                row.sitemap_found = sitemap_found
            if urls_discovered is not None:
                row.urls_discovered = urls_discovered
            if pages_crawled is not None:
                row.pages_crawled = pages_crawled
            if pages_failed is not None:
                row.pages_failed = pages_failed
            if pages_skipped is not None:
                row.pages_skipped = pages_skipped
            if pages_unchanged is not None:
                row.pages_unchanged = pages_unchanged
            if total_bytes_fetched is not None:
                row.total_bytes_fetched = total_bytes_fetched
            if summary is not None:
                row.summary_json = json.dumps(summary, separators=(",", ":"))
            if timings is not None:
                row.timings_json = json.dumps(timings, separators=(",", ":"))
            if error is not None:
                row.error = error
            if completed_at is not None:
                row.completed_at = completed_at
            session.flush()
            return self._crawl_row_to_record(row)

    def has_active_crawl(self, project_id: str) -> bool:
        """Return True if project_id currently has a queued or running crawl session."""
        with self._lock, self._db.session_scope() as session:
            row = session.scalar(
                select(CrawlSessionModel).where(
                    CrawlSessionModel.project_id == project_id,
                    CrawlSessionModel.status.in_(("queued", "running", "RUNNING")),
                )
            )
            return row is not None

    def recover_interrupted_crawls(self) -> int:
        """Mark any crawl sessions still queued/running on startup as interrupted."""
        now = datetime.now(timezone.utc)
        recovered = 0
        with self._lock, self._db.session_scope() as session:
            rows = session.scalars(
                select(CrawlSessionModel).where(
                    CrawlSessionModel.status.in_(("queued", "running", "RUNNING"))
                )
            ).all()
            for row in rows:
                row.status = "interrupted"
                if row.completed_at is None:
                    row.completed_at = now
                if not row.error:
                    row.error = "Crawl interrupted by application restart."
                recovered += 1
        return recovered

    def get_project_crawl_session(
        self,
        project_id: str,
        crawl_id: str,
    ) -> CrawlSessionDetail | None:
        """Retrieve a crawl session strictly scoped to project_id."""
        with self._lock, self._db.session_scope() as session:
            row = session.scalar(
                select(CrawlSessionModel).where(
                    CrawlSessionModel.crawl_id == crawl_id,
                    CrawlSessionModel.project_id == project_id,
                )
            )
            if row is None:
                return None
            return self._crawl_row_to_detail(row)

    def list_project_crawl_sessions(
        self,
        project_id: str,
        *,
        limit: int = 50,
    ) -> list[CrawlSessionDetail]:
        """List crawl sessions for project_id ordered newest-first."""
        with self._lock, self._db.session_scope() as session:
            rows = session.scalars(
                select(CrawlSessionModel)
                .where(CrawlSessionModel.project_id == project_id)
                .order_by(CrawlSessionModel.started_at.desc(), CrawlSessionModel.crawl_id.desc())
                .limit(limit)
            ).all()
            return [self._crawl_row_to_detail(row) for row in rows]

    def list_project_crawl_pages(
        self,
        project_id: str,
        crawl_id: str,
        *,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[CrawlPageListItem], int] | None:
        """List paginated crawled pages scoped to project_id and crawl_id."""
        with self._lock, self._db.session_scope() as session:
            crawl_row = session.scalar(
                select(CrawlSessionModel).where(
                    CrawlSessionModel.crawl_id == crawl_id,
                    CrawlSessionModel.project_id == project_id,
                )
            )
            if crawl_row is None:
                return None

            base_filter = [
                CrawledPageModel.crawl_id == crawl_id,
                CrawledPageModel.project_id == project_id,
            ]
            if status is not None and status.strip():
                base_filter.append(CrawledPageModel.fetch_status == status.strip())

            total = int(
                session.scalar(
                    select(func.count()).select_from(CrawledPageModel).where(*base_filter)
                )
                or 0
            )
            rows = session.scalars(
                select(CrawledPageModel)
                .where(*base_filter)
                .order_by(CrawledPageModel.depth.asc(), CrawledPageModel.fetched_at.asc())
                .offset(offset)
                .limit(limit)
            ).all()
            items = [
                CrawlPageListItem(
                    page_id=row.page_id,
                    crawl_id=row.crawl_id,
                    project_id=row.project_id or project_id,
                    requested_url=row.requested_url,
                    canonical_url=row.canonical_url,
                    final_url=row.final_url,
                    depth=row.depth,
                    discovery_source=row.discovery_source,
                    http_status=row.http_status,
                    fetch_status=row.fetch_status,
                    error=row.error,
                    page_title=row.page_title,
                    meta_description=row.meta_description,
                    word_count=row.word_count,
                    language=row.language,
                    fetched_at=row.fetched_at,
                )
                for row in rows
            ]
            return items, total

    def get_project_crawled_page(
        self,
        project_id: str,
        page_id: str,
    ) -> CrawlPageDetail | None:
        """Retrieve full crawled page detail strictly scoped to project_id."""
        with self._lock, self._db.session_scope() as session:
            row = session.scalar(
                select(CrawledPageModel).where(
                    CrawledPageModel.page_id == page_id,
                    CrawledPageModel.project_id == project_id,
                )
            )
            if row is None:
                return None
            extracted = (
                WebFetchResult.model_validate(json.loads(row.extracted_data_json))
                if row.extracted_data_json is not None
                else None
            )
            seo = (
                WebsiteSeoMetrics.model_validate(json.loads(row.seo_metrics_json))
                if row.seo_metrics_json is not None
                else None
            )
            return CrawlPageDetail(
                page_id=row.page_id,
                crawl_id=row.crawl_id,
                project_id=row.project_id or project_id,
                requested_url=row.requested_url,
                canonical_url=row.canonical_url,
                final_url=row.final_url,
                depth=row.depth,
                discovery_source=row.discovery_source,
                http_status=row.http_status,
                fetch_status=row.fetch_status,
                error=row.error,
                page_title=row.page_title,
                meta_description=row.meta_description,
                word_count=row.word_count,
                language=row.language,
                page_text=row.page_text,
                extracted_data=extracted,
                seo_metrics=seo,
                content_hash=row.content_hash,
                etag=row.etag,
                last_modified=row.last_modified,
                sitemap_lastmod=row.sitemap_lastmod,
                fetched_at=row.fetched_at,
            )

    def get_crawl_session(self, crawl_id: str) -> CrawlSessionRecord | None:
        """Retrieve a CrawlSession by crawl_id."""
        with self._lock, self._db.session_scope() as session:
            row = session.get(CrawlSessionModel, crawl_id)
            if row is None:
                return None
            return self._crawl_row_to_record(row)

    def list_crawl_sessions(
        self,
        *,
        task_id: str | None = None,
        project_id: str | None = None,
        root_domain: str | None = None,
        limit: int = 50,
    ) -> list[CrawlSessionRecord]:
        """List CrawlSession records newest-first with optional task, project, or domain filters."""
        with self._lock, self._db.session_scope() as session:
            stmt = select(CrawlSessionModel)
            if task_id is not None:
                stmt = stmt.where(CrawlSessionModel.task_id == task_id)
            if project_id is not None:
                stmt = stmt.where(CrawlSessionModel.project_id == project_id)
            if root_domain is not None:
                stmt = stmt.where(
                    CrawlSessionModel.root_domain == root_domain.strip().lower()
                )
            stmt = stmt.order_by(CrawlSessionModel.started_at.desc()).limit(limit)
            rows = session.scalars(stmt).all()
            return [self._crawl_row_to_record(row) for row in rows]

    def save_crawled_page(
        self,
        *,
        crawl_id: str,
        requested_url: str,
        canonical_url: str,
        project_id: str | None = None,
        depth: int = 0,
        discovery_source: DiscoverySource = "seed",
        fetch_status: PageFetchStatus = "COMPLETED",
        final_url: str | None = None,
        http_status: int | None = None,
        error: str | None = None,
        page_title: str | None = None,
        meta_description: str | None = None,
        word_count: int = 0,
        language: str | None = None,
        page_text: str | None = None,
        extracted_data: WebFetchResult | None = None,
        seo_metrics: WebsiteSeoMetrics | None = None,
        content_hash: str | None = None,
        etag: str | None = None,
        last_modified: str | None = None,
        sitemap_lastmod: str | None = None,
    ) -> CrawledPageRecord:
        """Persist an individual CrawledPage bound uniquely to (crawl_id, canonical_url)."""
        row = self._build_crawled_page_model(
            crawl_id=crawl_id,
            requested_url=requested_url,
            canonical_url=canonical_url,
            project_id=project_id,
            depth=depth,
            discovery_source=discovery_source,
            fetch_status=fetch_status,
            final_url=final_url,
            http_status=http_status,
            error=error,
            page_title=page_title,
            meta_description=meta_description,
            word_count=word_count,
            language=language,
            page_text=page_text,
            extracted_data=extracted_data,
            seo_metrics=seo_metrics,
            content_hash=content_hash,
            etag=etag,
            last_modified=last_modified,
            sitemap_lastmod=sitemap_lastmod,
        )
        with self._lock, self._db.session_scope() as session:
            session.add(row)
            session.flush()
            self._insert_fts_rows(session, [row])
            return self._page_row_to_record(row)

    @staticmethod
    def _build_crawled_page_model(
        *,
        crawl_id: str,
        requested_url: str,
        canonical_url: str,
        project_id: str | None = None,
        depth: int = 0,
        discovery_source: DiscoverySource = "seed",
        fetch_status: PageFetchStatus = "COMPLETED",
        final_url: str | None = None,
        http_status: int | None = None,
        error: str | None = None,
        page_title: str | None = None,
        meta_description: str | None = None,
        word_count: int = 0,
        language: str | None = None,
        page_text: str | None = None,
        extracted_data: WebFetchResult | None = None,
        seo_metrics: WebsiteSeoMetrics | None = None,
        extracted_json: str | None = None,
        seo_json: str | None = None,
        content_hash: str | None = None,
        etag: str | None = None,
        last_modified: str | None = None,
        sitemap_lastmod: str | None = None,
    ) -> CrawledPageModel:
        now = datetime.now(timezone.utc)
        page_id = uuid4().hex
        resolved_extracted_json = extracted_json
        if resolved_extracted_json is None and extracted_data is not None:
            resolved_extracted_json = json.dumps(
                extracted_data.model_dump(mode="json"), separators=(",", ":")
            )
        resolved_seo_json = seo_json
        if resolved_seo_json is None and seo_metrics is not None:
            resolved_seo_json = json.dumps(
                seo_metrics.model_dump(mode="json"), separators=(",", ":")
            )
        resolved_title = (
            page_title
            if page_title is not None
            else (extracted_data.page_title if extracted_data is not None else None)
        )
        resolved_meta_desc = (
            meta_description
            if meta_description is not None
            else (extracted_data.meta_description if extracted_data is not None else None)
        )
        return CrawledPageModel(
            page_id=page_id,
            crawl_id=crawl_id,
            project_id=project_id,
            requested_url=requested_url[:2048],
            canonical_url=canonical_url[:2048],
            final_url=final_url[:2048] if final_url else None,
            depth=depth,
            discovery_source=discovery_source,
            http_status=http_status,
            fetch_status=fetch_status,
            error=error,
            page_title=resolved_title[:500] if resolved_title else None,
            meta_description=resolved_meta_desc,
            word_count=word_count,
            language=language[:32] if language else None,
            page_text=page_text,
            extracted_data_json=resolved_extracted_json,
            seo_metrics_json=resolved_seo_json,
            content_hash=content_hash[:128] if content_hash else None,
            etag=etag[:512] if etag else None,
            last_modified=last_modified[:512] if last_modified else None,
            sitemap_lastmod=sitemap_lastmod[:128] if sitemap_lastmod else None,
            fetched_at=now,
        )

    def _insert_fts_rows(self, session: Any, rows: list[CrawledPageModel]) -> None:
        if not self._db.fts5_available or not rows:
            return
        try:
            payload = [
                {
                    "page_id": row.page_id,
                    "project_id": row.project_id or "",
                    "title": row.page_title or "",
                    "page_text": row.page_text or "",
                }
                for row in rows
            ]
            session.execute(
                text(
                    "INSERT INTO crawled_pages_fts (page_id, project_id, title, page_text) "
                    "VALUES (:page_id, :project_id, :title, :page_text)"
                ),
                payload,
            )
        except Exception as exc:
            logger.warning(
                "Failed to insert crawled_pages_fts rows; continuing",
                extra={"count": len(rows), "error": str(exc)},
            )

    def save_crawled_pages_batch(
        self,
        crawl_id: str,
        page_items: list[dict[str, Any]],
        *,
        session_updates: dict[str, Any] | None = None,
    ) -> int:
        """Persist a batch of crawled pages, FTS rows, and optional session counters in one transaction."""
        models = [self._build_crawled_page_model(**item) for item in page_items]
        with self._lock, self._db.session_scope() as session:
            if models:
                session.add_all(models)
                session.flush()
                self._insert_fts_rows(session, models)
            if session_updates:
                cs_row = session.get(CrawlSessionModel, crawl_id)
                if cs_row is not None:
                    for key, val in session_updates.items():
                        if val is not None and hasattr(cs_row, key):
                            setattr(cs_row, key, val)
        return len(models)

    def get_latest_completed_crawl_pages(
        self,
        project_id: str,
    ) -> dict[str, CrawledPageModel]:
        """Return previous successful/unchanged page rows keyed by canonical_url for incremental crawls."""
        with self._lock, self._db.session_scope() as session:
            latest = session.scalar(
                select(CrawlSessionModel)
                .where(
                    CrawlSessionModel.project_id == project_id,
                    CrawlSessionModel.status == "completed",
                )
                .order_by(
                    CrawlSessionModel.started_at.desc(),
                    CrawlSessionModel.crawl_id.desc(),
                )
            )
            if latest is None:
                return {}
            rows = session.scalars(
                select(CrawledPageModel).where(
                    CrawledPageModel.crawl_id == latest.crawl_id,
                    CrawledPageModel.project_id == project_id,
                    CrawledPageModel.fetch_status.in_(("success", "unchanged")),
                )
            ).all()
            return {row.canonical_url: row for row in rows}

    def get_crawled_page(self, page_id: str) -> CrawledPageRecord | None:
        """Retrieve a single CrawledPage by page_id."""
        with self._lock, self._db.session_scope() as session:
            row = session.get(CrawledPageModel, page_id)
            if row is None:
                return None
            return self._page_row_to_record(row)

    def list_crawled_pages(self, crawl_id: str) -> list[CrawledPageRecord]:
        """List all CrawledPage records belonging to crawl_id ordered chronologically."""
        with self._lock, self._db.session_scope() as session:
            rows = session.scalars(
                select(CrawledPageModel)
                .where(CrawledPageModel.crawl_id == crawl_id)
                .order_by(CrawledPageModel.depth.asc(), CrawledPageModel.fetched_at.asc())
            ).all()
            return [self._page_row_to_record(row) for row in rows]

    def save_findings(
        self,
        analysis_id: str,
        findings: list[WebsiteFindingCreate],
    ) -> list[WebsiteFindingRecord]:
        """Persist source-linked WebsiteFinding records for an analysis."""
        now = datetime.now(timezone.utc)
        saved_rows: list[WebsiteFindingModel] = []
        with self._lock, self._db.session_scope() as session:
            for item in findings:
                row = WebsiteFindingModel(
                    finding_id=uuid4().hex,
                    analysis_id=analysis_id,
                    crawl_id=item.crawl_id,
                    page_id=item.page_id,
                    source_url=item.source_url[:2048] if item.source_url else None,
                    section=item.section[:64],
                    category=item.category[:64],
                    finding=item.finding,
                    evidence=item.evidence,
                    confidence=item.confidence,
                    basis=item.basis,
                    created_at=now,
                )
                session.add(row)
                saved_rows.append(row)
            session.flush()
            return [self._finding_row_to_record(row) for row in saved_rows]

    def list_findings(
        self,
        analysis_id: str,
        *,
        section: str | None = None,
    ) -> list[WebsiteFindingRecord]:
        """Retrieve persisted source-linked findings for analysis_id."""
        with self._lock, self._db.session_scope() as session:
            stmt = select(WebsiteFindingModel).where(
                WebsiteFindingModel.analysis_id == analysis_id
            )
            if section is not None:
                stmt = stmt.where(WebsiteFindingModel.section == section)
            stmt = stmt.order_by(WebsiteFindingModel.created_at.asc())
            rows = session.scalars(stmt).all()
            return [self._finding_row_to_record(row) for row in rows]

    @staticmethod
    def _row_to_report(row: WebsiteAnalysisModel) -> WebsiteAnalysisReport:
        extracted = WebFetchResult.model_validate(json.loads(row.extracted_data_json))
        seo_metrics = WebsiteSeoMetrics.model_validate(json.loads(row.seo_metrics_json))
        ai_analysis = (
            WebsiteAiAnalysis.model_validate(json.loads(row.ai_analysis_json))
            if row.ai_analysis_json is not None
            else None
        )
        completeness: ExtractionCompleteness = row.extraction_completeness  # type: ignore[assignment]
        ai_status: AiAnalysisStatus = row.ai_analysis_status  # type: ignore[assignment]
        scope: AnalysisScope = (
            "multi_page" if row.analysis_scope == "multi_page" else "single_page"
        )
        return WebsiteAnalysisReport(
            analysis_id=row.analysis_id,
            task_id=row.task_id,
            project_id=row.project_id,
            crawl_id=row.crawl_id,
            business_profile_id=row.business_profile_id,
            analysis_scope=scope,
            requested_url=row.requested_url,
            final_url=row.final_url,
            http_status=row.http_status,
            model_used=row.model_used,
            extraction_completeness=completeness,
            ai_analysis_status=ai_status,
            ai_error=row.ai_error,
            analysis_partial=row.analysis_partial,
            truncation_disclosure=row.truncation_disclosure,
            extracted_data=extracted,
            seo_metrics=seo_metrics,
            ai_analysis=ai_analysis,
            created_at=row.created_at,
        )

    @staticmethod
    def _crawl_row_to_record(row: CrawlSessionModel) -> CrawlSessionRecord:
        status: CrawlSessionStatus = row.status  # type: ignore[assignment]
        summary_data = json.loads(row.summary_json) if row.summary_json else None
        timings_data = json.loads(row.timings_json) if getattr(row, "timings_json", None) else None
        return CrawlSessionRecord(
            crawl_id=row.crawl_id,
            task_id=row.task_id,
            project_id=row.project_id,
            seed_url=row.seed_url,
            root_domain=row.root_domain,
            status=status,
            max_pages=row.max_pages,
            max_depth=row.max_depth,
            crawl_mode=getattr(row, "crawl_mode", "full"),
            current_concurrency=getattr(row, "current_concurrency", 1),
            use_sitemap=row.use_sitemap,
            sitemap_found=row.sitemap_found,
            urls_discovered=row.urls_discovered,
            pages_crawled=row.pages_crawled,
            pages_failed=row.pages_failed,
            pages_skipped=row.pages_skipped,
            pages_unchanged=getattr(row, "pages_unchanged", 0),
            total_bytes_fetched=row.total_bytes_fetched,
            summary=summary_data,
            timings=timings_data,
            error=row.error,
            started_at=row.started_at,
            completed_at=row.completed_at,
        )

    @staticmethod
    def _crawl_row_to_detail(row: CrawlSessionModel) -> CrawlSessionDetail:
        summary_obj = (
            CrawlSiteSummary.model_validate(json.loads(row.summary_json))
            if row.summary_json
            else None
        )
        timings_obj = (
            CrawlTimings.model_validate(json.loads(row.timings_json))
            if getattr(row, "timings_json", None)
            else None
        )
        return CrawlSessionDetail(
            crawl_id=row.crawl_id,
            project_id=row.project_id or "",
            seed_url=row.seed_url,
            root_domain=row.root_domain,
            status=row.status,
            max_pages=row.max_pages,
            max_depth=row.max_depth,
            crawl_mode=getattr(row, "crawl_mode", "full"),
            current_concurrency=getattr(row, "current_concurrency", 1),
            use_sitemap=row.use_sitemap,
            sitemap_found=row.sitemap_found,
            urls_discovered=row.urls_discovered,
            pages_crawled=row.pages_crawled,
            pages_failed=row.pages_failed,
            pages_skipped=row.pages_skipped,
            pages_unchanged=getattr(row, "pages_unchanged", 0),
            total_bytes_fetched=row.total_bytes_fetched,
            summary=summary_obj,
            timings=timings_obj,
            error=row.error,
            started_at=row.started_at,
            completed_at=row.completed_at,
        )

    @staticmethod
    def _page_row_to_record(row: CrawledPageModel) -> CrawledPageRecord:
        extracted = (
            WebFetchResult.model_validate(json.loads(row.extracted_data_json))
            if row.extracted_data_json is not None
            else None
        )
        seo = (
            WebsiteSeoMetrics.model_validate(json.loads(row.seo_metrics_json))
            if row.seo_metrics_json is not None
            else None
        )
        source: DiscoverySource = row.discovery_source  # type: ignore[assignment]
        status: PageFetchStatus = row.fetch_status  # type: ignore[assignment]
        return CrawledPageRecord(
            page_id=row.page_id,
            crawl_id=row.crawl_id,
            project_id=row.project_id,
            requested_url=row.requested_url,
            canonical_url=row.canonical_url,
            final_url=row.final_url,
            depth=row.depth,
            discovery_source=source,
            http_status=row.http_status,
            fetch_status=status,
            error=row.error,
            page_title=row.page_title,
            meta_description=row.meta_description,
            word_count=row.word_count,
            language=row.language,
            page_text=row.page_text,
            extracted_data=extracted,
            seo_metrics=seo,
            content_hash=row.content_hash,
            etag=getattr(row, "etag", None),
            last_modified=getattr(row, "last_modified", None),
            sitemap_lastmod=getattr(row, "sitemap_lastmod", None),
            fetched_at=row.fetched_at,
        )

    @staticmethod
    def _finding_row_to_record(row: WebsiteFindingModel) -> WebsiteFindingRecord:
        conf: ConfidenceLevel = row.confidence  # type: ignore[assignment]
        basis: FindingBasis = row.basis  # type: ignore[assignment]
        return WebsiteFindingRecord(
            finding_id=row.finding_id,
            analysis_id=row.analysis_id,
            crawl_id=row.crawl_id,
            page_id=row.page_id,
            source_url=row.source_url,
            section=row.section,
            category=row.category,
            finding=row.finding,
            evidence=row.evidence,
            confidence=conf,
            basis=basis,
            created_at=row.created_at,
        )
