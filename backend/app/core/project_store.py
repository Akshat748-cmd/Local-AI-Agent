"""SQLite persistence store for marketing Projects and strict project isolation."""

from datetime import datetime, timezone
import json
from threading import RLock
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.database.engine import DatabaseManager
from app.database.models import (
    BusinessProfileModel,
    CrawlSessionModel,
    ProjectModel,
    WebsiteAnalysisModel,
)
from app.schemas.projects import (
    ProjectRecord,
    ProjectScopedResources,
    ProjectStatus,
    validate_project_website_url,
)
from app.schemas.website import (
    AnalysisScope,
    BusinessProfileRecord,
    CrawlSessionRecord,
    CrawlSessionStatus,
    WebsiteAnalysisSummaryItem,
)

_UNSET = object()


class ProjectStoreError(Exception):
    """Base error raised by ProjectStore."""

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ProjectNotFoundError(ProjectStoreError):
    """Raised when a requested project_id does not exist."""

    def __init__(self, project_id: str) -> None:
        super().__init__(f"Project '{project_id}' was not found.", status_code=404)


class ProjectConflictError(ProjectStoreError):
    """Raised when two active projects share the same root_domain."""

    def __init__(self, root_domain: str) -> None:
        super().__init__(
            f"An active project already exists for domain '{root_domain}'.",
            status_code=409,
        )


class ProjectStore:
    """Thread-safe SQLite persistence for Projects and project-isolated intelligence reads."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db
        self._lock = RLock()

    def create_project(
        self,
        *,
        name: str,
        website_url: str,
        description: str | None = None,
        is_own_site: bool = False,
    ) -> ProjectRecord:
        """Create a new active project after URL validation and active-domain uniqueness check."""
        cleaned_name = name.strip()
        if not cleaned_name or len(cleaned_name) > 200:
            raise ProjectStoreError(
                "Project name must be between 1 and 200 characters.",
                status_code=422,
            )

        try:
            canonical_url, root_domain = validate_project_website_url(website_url)
        except ValueError as exc:
            raise ProjectStoreError(str(exc), status_code=422) from exc

        cleaned_description = description.strip() if isinstance(description, str) else None
        if cleaned_description == "":
            cleaned_description = None

        now = datetime.now(timezone.utc)
        project_id = uuid4().hex

        try:
            with self._lock, self._db.session_scope() as session:
                existing_active = session.scalar(
                    select(ProjectModel).where(
                        ProjectModel.root_domain == root_domain,
                        ProjectModel.status == "active",
                    )
                )
                if existing_active is not None:
                    raise ProjectConflictError(root_domain)

                row = ProjectModel(
                    project_id=project_id,
                    name=cleaned_name,
                    website_url=canonical_url[:2048],
                    root_domain=root_domain[:255],
                    description=cleaned_description,
                    is_own_site=bool(is_own_site),
                    status="active",
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
                session.flush()
                return self._row_to_record(row)
        except IntegrityError as exc:
            raise ProjectConflictError(root_domain) from exc

    def get_project(self, project_id: str) -> ProjectRecord | None:
        """Retrieve a single project by project_id."""
        with self._lock, self._db.session_scope() as session:
            row = session.get(ProjectModel, project_id)
            if row is None:
                return None
            return self._row_to_record(row)

    def list_projects(
        self,
        *,
        status: ProjectStatus | None = None,
        limit: int = 50,
    ) -> list[ProjectRecord]:
        """List projects newest-first, optionally filtered by status."""
        with self._lock, self._db.session_scope() as session:
            stmt = select(ProjectModel)
            if status is not None:
                stmt = stmt.where(ProjectModel.status == status)
            rows = session.scalars(
                stmt.order_by(
                    ProjectModel.created_at.desc(),
                    ProjectModel.project_id.desc(),
                ).limit(limit)
            ).all()
            return [self._row_to_record(row) for row in rows]

    def update_project(
        self,
        project_id: str,
        *,
        name: str | None = None,
        description: str | None | object = _UNSET,
        status: ProjectStatus | None = None,
        is_own_site: bool | None = None,
    ) -> ProjectRecord:
        """Update name, description, or status on an existing project and bump updated_at."""
        now = datetime.now(timezone.utc)
        try:
            with self._lock, self._db.session_scope() as session:
                row = session.get(ProjectModel, project_id)
                if row is None:
                    raise ProjectNotFoundError(project_id)

                if status == "active" and row.status != "active":
                    conflict = session.scalar(
                        select(ProjectModel).where(
                            ProjectModel.root_domain == row.root_domain,
                            ProjectModel.status == "active",
                            ProjectModel.project_id != project_id,
                        )
                    )
                    if conflict is not None:
                        raise ProjectConflictError(row.root_domain)

                if name is not None:
                    cleaned_name = name.strip()
                    if not cleaned_name or len(cleaned_name) > 200:
                        raise ProjectStoreError(
                            "Project name must be between 1 and 200 characters.",
                            status_code=422,
                        )
                    row.name = cleaned_name

                if description is not _UNSET:
                    if description is None:
                        row.description = None
                    elif isinstance(description, str):
                        cleaned_desc = description.strip()
                        row.description = cleaned_desc if cleaned_desc else None

                if status is not None:
                    row.status = status

                if is_own_site is not None:
                    row.is_own_site = bool(is_own_site)

                row.updated_at = now
                session.flush()
                return self._row_to_record(row)
        except IntegrityError as exc:
            raise ProjectConflictError(row.root_domain) from exc

    def archive_project(self, project_id: str) -> ProjectRecord:
        """Soft-delete a project by marking its status 'archived'."""
        return self.update_project(project_id, status="archived")

    def list_project_business_profiles(
        self,
        project_id: str,
        *,
        limit: int = 100,
    ) -> list[BusinessProfileRecord]:
        """Return only business_profiles rows belonging strictly to project_id."""
        with self._lock, self._db.session_scope() as session:
            rows = session.scalars(
                select(BusinessProfileModel)
                .where(BusinessProfileModel.project_id == project_id)
                .order_by(BusinessProfileModel.updated_at.desc())
                .limit(limit)
            ).all()
            return [
                BusinessProfileRecord(
                    profile_id=row.profile_id,
                    project_id=row.project_id,
                    root_domain=row.root_domain,
                    canonical_url=row.canonical_url,
                    company_name=row.company_name,
                    industry=row.industry,
                    target_audience=row.target_audience,
                    positioning_summary=row.positioning_summary,
                    usps=json.loads(row.usps_json),
                    products_services=json.loads(row.products_services_json),
                    brand_identity=json.loads(row.brand_identity_json),
                    contacts=json.loads(row.contacts_json),
                    social_links=json.loads(row.social_links_json),
                    tech_stack=json.loads(row.tech_stack_json),
                    latest_analysis_id=row.latest_analysis_id,
                    created_at=row.created_at,
                    updated_at=row.updated_at,
                )
                for row in rows
            ]

    def list_project_crawl_sessions(
        self,
        project_id: str,
        *,
        limit: int = 100,
    ) -> list[CrawlSessionRecord]:
        """Return only crawl_sessions rows belonging strictly to project_id."""
        with self._lock, self._db.session_scope() as session:
            rows = session.scalars(
                select(CrawlSessionModel)
                .where(CrawlSessionModel.project_id == project_id)
                .order_by(CrawlSessionModel.started_at.desc())
                .limit(limit)
            ).all()
            return [
                CrawlSessionRecord(
                    crawl_id=row.crawl_id,
                    task_id=row.task_id,
                    project_id=row.project_id,
                    seed_url=row.seed_url,
                    root_domain=row.root_domain,
                    status=row.status,  # type: ignore[arg-type]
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
                    timings=json.loads(row.timings_json)
                    if getattr(row, "timings_json", None)
                    else None,
                    error=row.error,
                    started_at=row.started_at,
                    completed_at=row.completed_at,
                )
                for row in rows
            ]

    def list_project_website_analyses(
        self,
        project_id: str,
        *,
        limit: int = 100,
    ) -> list[WebsiteAnalysisSummaryItem]:
        """Return only website_analyses rows belonging strictly to project_id."""
        with self._lock, self._db.session_scope() as session:
            rows = session.scalars(
                select(WebsiteAnalysisModel)
                .where(WebsiteAnalysisModel.project_id == project_id)
                .order_by(WebsiteAnalysisModel.created_at.desc())
                .limit(limit)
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
                    "multi_page" if row.analysis_scope == "multi_page" else "single_page"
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

    def get_project_resources(
        self,
        project_id: str,
        *,
        limit: int = 100,
    ) -> ProjectScopedResources:
        """Return business_profiles, crawl_sessions, and website_analyses scoped strictly to project_id."""
        if self.get_project(project_id) is None:
            raise ProjectNotFoundError(project_id)
        return ProjectScopedResources(
            project_id=project_id,
            business_profiles=self.list_project_business_profiles(project_id, limit=limit),
            crawl_sessions=self.list_project_crawl_sessions(project_id, limit=limit),
            website_analyses=self.list_project_website_analyses(project_id, limit=limit),
        )

    @staticmethod
    def _row_to_record(row: ProjectModel) -> ProjectRecord:
        project_status: ProjectStatus = "archived" if row.status == "archived" else "active"
        return ProjectRecord(
            project_id=row.project_id,
            name=row.name,
            website_url=row.website_url,
            root_domain=row.root_domain,
            description=row.description,
            is_own_site=bool(getattr(row, "is_own_site", False)),
            status=project_status,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
