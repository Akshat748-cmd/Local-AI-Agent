"""SQLite persistence store for Website Intelligence reports, crawls, pages, and findings."""

from datetime import datetime, timezone
import json
from threading import RLock
from typing import Any
from uuid import uuid4

from sqlalchemy import delete, func, insert, or_, select, text, update

from app.core.logging import get_logger
from app.core.website_analyzer import WebsiteAnalysisOutcome
from app.database.engine import DatabaseManager
from app.database.models import (
    CrawledPageModel,
    CrawlSessionModel,
    PageImageModel,
    PageLinkModel,
    WebsiteAnalysisModel,
    WebsiteFindingModel,
)
from app.schemas.crawls import (
    CrawlLinksSummary,
    CrawlPageDetail,
    CrawlPageListItem,
    PageImageItem,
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
            detail = self._crawl_row_to_detail(row)
            counts = session.execute(
                select(CrawledPageModel.fetch_status, func.count())
                .where(CrawledPageModel.crawl_id == crawl_id)
                .group_by(CrawledPageModel.fetch_status)
            ).all()
            detail.status_counts = {str(s): int(c) for s, c in counts}
            return detail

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
        query: str | None = None,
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
            if query is not None and query.strip():
                like = f"%{query.strip()[:200]}%"
                base_filter.append(
                    or_(
                        CrawledPageModel.canonical_url.ilike(like),
                        CrawledPageModel.page_title.ilike(like),
                    )
                )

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
                    main_word_count=row.main_word_count or 0,
                    inlinks_count=row.inlinks_count or 0,
                    outlinks_count=row.outlinks_count or 0,
                    noindex=bool(row.noindex),
                    nofollow=bool(row.nofollow),
                    canonical_url_declared=row.canonical_url_declared,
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
                main_text=row.main_text,
                main_word_count=row.main_word_count or 0,
                canonical_url_declared=row.canonical_url_declared,
                robots_meta=row.robots_meta,
                noindex=bool(row.noindex),
                nofollow=bool(row.nofollow),
                inlinks_count=row.inlinks_count or 0,
                outlinks_count=row.outlinks_count or 0,
                images=[
                    PageImageItem(
                        src=img.src,
                        alt=img.alt,
                        width=img.width,
                        height=img.height,
                        in_main_content=bool(img.in_main_content),
                        is_logo=bool(img.is_logo),
                        source_page_type=img.source_page_type,
                    )
                    for img in session.scalars(
                        select(PageImageModel)
                        .where(PageImageModel.page_id == row.page_id)
                        .order_by(PageImageModel.image_id.asc())
                    ).all()
                ],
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
        main_text: str | None = None,
        main_word_count: int = 0,
        canonical_url_declared: str | None = None,
        robots_meta: str | None = None,
        noindex: bool = False,
        nofollow: bool = False,
        links_json: str | None = None,
        images_json: str | None = None,
        head_assets_json: str | None = None,
        page_type: str | None = None,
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
            main_text=main_text,
            main_word_count=int(main_word_count or 0),
            canonical_url_declared=(
                canonical_url_declared[:2048] if canonical_url_declared else None
            ),
            robots_meta=robots_meta[:256] if robots_meta else None,
            noindex=bool(noindex),
            nofollow=bool(nofollow),
            links_json=links_json,
            images_json=images_json,
            head_assets_json=head_assets_json,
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
                    "page_text": row.main_text or row.page_text or "",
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

    @staticmethod
    def _insert_link_and_image_rows(
        session: Any,
        rows: list[CrawledPageModel],
        page_types: list[str | None],
    ) -> None:
        """Materialize page_links / page_images rows from each page's JSON payloads."""
        link_rows: list[dict[str, Any]] = []
        image_rows: list[dict[str, Any]] = []
        for row, page_type in zip(rows, page_types):
            if row.fetch_status not in ("success", "unchanged"):
                continue
            if row.links_json:
                try:
                    links = json.loads(row.links_json)
                except ValueError:
                    links = []
                for link in links:
                    to_url = str(link.get("to_url") or "")[:2048]
                    if not to_url:
                        continue
                    link_rows.append(
                        {
                            "crawl_id": row.crawl_id,
                            "project_id": row.project_id,
                            "from_page_id": row.page_id,
                            "to_url": to_url,
                            "anchor_text": (link.get("anchor_text") or None) and str(link.get("anchor_text"))[:200],
                            "is_internal": bool(link.get("is_internal")),
                            "rel_nofollow": bool(link.get("rel_nofollow")),
                            "position": str(link.get("position") or "other")[:16],
                        }
                    )
            if row.images_json:
                try:
                    images = json.loads(row.images_json)
                except ValueError:
                    images = []
                seen: set[str] = set()
                for img in images:
                    src = str(img.get("src") or "")[:2048]
                    if not src or src in seen:
                        continue
                    seen.add(src)
                    image_rows.append(
                        {
                            "crawl_id": row.crawl_id,
                            "project_id": row.project_id,
                            "page_id": row.page_id,
                            "src": src,
                            "alt": (img.get("alt") or None) and str(img.get("alt"))[:300],
                            "width": img.get("width"),
                            "height": img.get("height"),
                            "in_main_content": bool(img.get("in_main_content", True)),
                            "is_logo": bool(img.get("is_logo")),
                            "source_page_type": page_type
                            if page_type in {"case_studies", "products"}
                            else None,
                        }
                    )
        if link_rows:
            session.execute(insert(PageLinkModel), link_rows)
        if image_rows:
            session.execute(insert(PageImageModel), image_rows)

    def save_crawled_pages_batch(
        self,
        crawl_id: str,
        page_items: list[dict[str, Any]],
        *,
        session_updates: dict[str, Any] | None = None,
    ) -> int:
        """Persist a batch of crawled pages, FTS rows, and optional session counters in one transaction."""
        models = [self._build_crawled_page_model(**item) for item in page_items]
        page_types = [item.get("page_type") for item in page_items]
        with self._lock, self._db.session_scope() as session:
            if models:
                session.add_all(models)
                session.flush()
                self._insert_fts_rows(session, models)
                self._insert_link_and_image_rows(session, models, page_types)
            if session_updates:
                cs_row = session.get(CrawlSessionModel, crawl_id)
                if cs_row is not None:
                    for key, val in session_updates.items():
                        if val is not None and hasattr(cs_row, key):
                            setattr(cs_row, key, val)
        return len(models)

    # ------------------------------------------------------------------
    # Post-crawl data quality helpers
    # ------------------------------------------------------------------

    def load_main_texts(self, crawl_id: str) -> dict[str, str]:
        """Return {page_id: main_text} for successful/unchanged pages of a crawl."""
        with self._lock, self._db.session_scope() as session:
            rows = session.execute(
                select(CrawledPageModel.page_id, CrawledPageModel.main_text).where(
                    CrawledPageModel.crawl_id == crawl_id,
                    CrawledPageModel.fetch_status.in_(("success", "unchanged")),
                )
            ).all()
            return {str(pid): (txt or "") for pid, txt in rows}

    def update_main_texts(self, crawl_id: str, updates: dict[str, str]) -> int:
        """Rewrite main_text/main_word_count for pages and refresh their FTS rows."""
        if not updates:
            return 0
        with self._lock, self._db.session_scope() as session:
            rows = session.scalars(
                select(CrawledPageModel).where(
                    CrawledPageModel.crawl_id == crawl_id,
                    CrawledPageModel.page_id.in_(list(updates.keys())),
                )
            ).all()
            for row in rows:
                new_text = updates.get(row.page_id, row.main_text or "")
                row.main_text = new_text
                row.main_word_count = len(new_text.split()) if new_text else 0
            session.flush()
            if self._db.fts5_available and rows:
                try:
                    session.execute(
                        text("DELETE FROM crawled_pages_fts WHERE page_id = :pid"),
                        [{"pid": row.page_id} for row in rows],
                    )
                except Exception as exc:  # pragma: no cover - FTS optional
                    logger.warning("FTS delete failed", extra={"error": str(exc)})
                self._insert_fts_rows(session, list(rows))
            return len(rows)

    def get_crawl_link_graph_inputs(
        self, crawl_id: str
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return (pages, links) for link-graph analysis of one crawl."""
        with self._lock, self._db.session_scope() as session:
            page_rows = session.execute(
                select(
                    CrawledPageModel.page_id,
                    CrawledPageModel.canonical_url,
                    CrawledPageModel.final_url,
                    CrawledPageModel.page_title,
                    CrawledPageModel.fetch_status,
                    CrawledPageModel.depth,
                    CrawledPageModel.http_status,
                    CrawledPageModel.error,
                ).where(CrawledPageModel.crawl_id == crawl_id)
            ).all()
            link_rows = session.execute(
                select(
                    PageLinkModel.from_page_id,
                    PageLinkModel.to_url,
                    PageLinkModel.is_internal,
                    PageLinkModel.position,
                ).where(PageLinkModel.crawl_id == crawl_id)
            ).all()
        pages = [
            {
                "page_id": r[0],
                "canonical_url": r[1],
                "final_url": r[2],
                "title": r[3],
                "fetch_status": r[4],
                "depth": r[5],
                "http_status": r[6],
                "error": r[7],
            }
            for r in page_rows
        ]
        links = [
            {"from_page_id": r[0], "to_url": r[1], "is_internal": bool(r[2]), "position": r[3]}
            for r in link_rows
        ]
        return pages, links

    def save_link_graph_results(
        self,
        crawl_id: str,
        *,
        counts: dict[str, tuple[int, int]],
        links_summary: dict[str, Any],
    ) -> None:
        """Persist per-page inlinks/outlinks counts and the crawl-level links summary."""
        with self._lock, self._db.session_scope() as session:
            for page_id, (inlinks, outlinks) in counts.items():
                session.execute(
                    update(CrawledPageModel)
                    .where(
                        CrawledPageModel.crawl_id == crawl_id,
                        CrawledPageModel.page_id == page_id,
                    )
                    .values(inlinks_count=inlinks, outlinks_count=outlinks)
                )
            cs_row = session.get(CrawlSessionModel, crawl_id)
            if cs_row is not None:
                cs_row.links_summary_json = json.dumps(links_summary, separators=(",", ":"))

    def get_analysis_inputs(self, crawl_id: str) -> dict[str, Any]:
        """Rows needed by brand kit / tech / keyword analysis for one crawl."""
        with self._lock, self._db.session_scope() as session:
            cs_row = session.get(CrawlSessionModel, crawl_id)
            summary = json.loads(cs_row.summary_json) if cs_row is not None and cs_row.summary_json else {}
            rows = session.execute(
                select(
                    CrawledPageModel.page_id,
                    CrawledPageModel.canonical_url,
                    CrawledPageModel.depth,
                    CrawledPageModel.page_title,
                    CrawledPageModel.meta_description,
                    CrawledPageModel.extracted_data_json,
                    CrawledPageModel.main_text,
                    CrawledPageModel.page_text,
                    CrawledPageModel.head_assets_json,
                ).where(
                    CrawledPageModel.crawl_id == crawl_id,
                    CrawledPageModel.fetch_status.in_(("success", "unchanged")),
                )
            ).all()
            ext_rows = session.execute(
                select(PageLinkModel.from_page_id, PageLinkModel.to_url).where(
                    PageLinkModel.crawl_id == crawl_id,
                    PageLinkModel.is_internal.is_(False),
                )
            ).all()
            logo_rows = session.execute(
                select(PageImageModel.src, CrawledPageModel.canonical_url, CrawledPageModel.depth)
                .join(CrawledPageModel, CrawledPageModel.page_id == PageImageModel.page_id)
                .where(PageImageModel.crawl_id == crawl_id, PageImageModel.is_logo.is_(True))
            ).all()
        keys = (
            "page_id",
            "canonical_url",
            "depth",
            "page_title",
            "meta_description",
            "extracted_data_json",
            "main_text",
            "page_text",
            "head_assets_json",
        )
        external: dict[str, list[str]] = {}
        for from_id, to_url in ext_rows:
            bucket = external.setdefault(from_id, [])
            if len(bucket) < 200:
                bucket.append(to_url)
        return {
            "summary": summary,
            "pages": [dict(zip(keys, r)) for r in rows],
            "external_links": external,
            "logo_images": [
                {"src": r[0], "page_url": r[1], "depth": r[2]} for r in logo_rows
            ],
        }

    def save_analysis_results(
        self,
        crawl_id: str,
        *,
        brand_kit: dict[str, Any],
        tech: dict[str, Any],
        keywords: dict[str, Any],
    ) -> None:
        with self._lock, self._db.session_scope() as session:
            cs_row = session.get(CrawlSessionModel, crawl_id)
            if cs_row is None:
                raise KeyError(f"CrawlSession '{crawl_id}' was not found.")
            cs_row.brand_kit_json = json.dumps(brand_kit, separators=(",", ":"))
            cs_row.tech_json = json.dumps(tech, separators=(",", ":"))
            cs_row.keywords_json = json.dumps(keywords, separators=(",", ":"))

    def get_crawl_analysis(
        self, project_id: str, crawl_id: str, kind: str
    ) -> tuple[str, dict[str, Any] | None] | None:
        """Return (crawl_status, analysis or None) for kind in brand_kit|tech|keywords; None if not found."""
        column = {"brand_kit": "brand_kit_json", "tech": "tech_json", "keywords": "keywords_json"}[kind]
        with self._lock, self._db.session_scope() as session:
            row = session.scalar(
                select(CrawlSessionModel).where(
                    CrawlSessionModel.crawl_id == crawl_id,
                    CrawlSessionModel.project_id == project_id,
                )
            )
            if row is None:
                return None
            raw = getattr(row, column, None)
            return row.status, (json.loads(raw) if raw else None)

    def get_crawl_status_counts(self, crawl_id: str) -> dict[str, int]:
        with self._lock, self._db.session_scope() as session:
            rows = session.execute(
                select(CrawledPageModel.fetch_status, func.count())
                .where(CrawledPageModel.crawl_id == crawl_id)
                .group_by(CrawledPageModel.fetch_status)
            ).all()
        return {str(status): int(count) for status, count in rows}

    def export_crawl_rows(
        self,
        project_id: str,
        crawl_id: str,
        what: str,
    ) -> list[dict[str, Any]] | None:
        """Return flat export rows for pages/links/images of a project's crawl (None if not found)."""
        with self._lock, self._db.session_scope() as session:
            crawl_row = session.scalar(
                select(CrawlSessionModel).where(
                    CrawlSessionModel.crawl_id == crawl_id,
                    CrawlSessionModel.project_id == project_id,
                )
            )
            if crawl_row is None:
                return None
            pages = session.scalars(
                select(CrawledPageModel)
                .where(
                    CrawledPageModel.crawl_id == crawl_id,
                    CrawledPageModel.project_id == project_id,
                )
                .order_by(CrawledPageModel.depth.asc(), CrawledPageModel.fetched_at.asc())
            ).all()
            url_by_page = {p.page_id: p.canonical_url for p in pages}
            if what == "pages":
                return [
                    {
                        "url": p.canonical_url,
                        "final_url": p.final_url,
                        "title": p.page_title,
                        "meta_description": p.meta_description,
                        "fetch_status": p.fetch_status,
                        "http_status": p.http_status,
                        "depth": p.depth,
                        "discovery_source": p.discovery_source,
                        "word_count": p.word_count,
                        "main_word_count": p.main_word_count or 0,
                        "inlinks": p.inlinks_count or 0,
                        "outlinks": p.outlinks_count or 0,
                        "noindex": bool(p.noindex),
                        "nofollow": bool(p.nofollow),
                        "canonical_declared": p.canonical_url_declared,
                        "language": p.language,
                        "error": p.error,
                        "fetched_at": p.fetched_at.isoformat() if p.fetched_at else None,
                        "main_text": p.main_text,
                    }
                    for p in pages
                ]
            if what == "links":
                rows = session.scalars(
                    select(PageLinkModel)
                    .where(
                        PageLinkModel.crawl_id == crawl_id,
                        PageLinkModel.project_id == project_id,
                    )
                    .order_by(PageLinkModel.link_id.asc())
                ).all()
                return [
                    {
                        "from_url": url_by_page.get(r.from_page_id),
                        "to_url": r.to_url,
                        "anchor_text": r.anchor_text,
                        "is_internal": bool(r.is_internal),
                        "rel_nofollow": bool(r.rel_nofollow),
                        "position": r.position,
                    }
                    for r in rows
                ]
            if what == "images":
                rows = session.scalars(
                    select(PageImageModel)
                    .where(
                        PageImageModel.crawl_id == crawl_id,
                        PageImageModel.project_id == project_id,
                    )
                    .order_by(PageImageModel.image_id.asc())
                ).all()
                return [
                    {
                        "page_url": url_by_page.get(r.page_id),
                        "src": r.src,
                        "alt": r.alt,
                        "width": r.width,
                        "height": r.height,
                        "in_main_content": bool(r.in_main_content),
                        "is_logo": bool(r.is_logo),
                        "source_page_type": r.source_page_type,
                    }
                    for r in rows
                ]
            return []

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
        links_obj = (
            CrawlLinksSummary.model_validate(json.loads(row.links_summary_json))
            if getattr(row, "links_summary_json", None)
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
            links_summary=links_obj,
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
