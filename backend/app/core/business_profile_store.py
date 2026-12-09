"""SQLite persistence store for domain-keyed Business Intelligence profiles."""

from datetime import datetime, timezone
import json
from threading import RLock
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from app.database.engine import DatabaseManager
from app.database.models import BusinessProfileModel, WebsiteAnalysisModel
from app.schemas.website import (
    AnalysisScope,
    BusinessProfileRecord,
    WebsiteAnalysisSummaryItem,
)


def _normalize_domain(root_domain: str) -> str:
    cleaned = root_domain.strip().rstrip(".").lower()
    if not cleaned:
        raise ValueError("root_domain cannot be empty.")
    return cleaned


class BusinessProfileStore:
    """Stores, updates, and retrieves persistent domain-keyed business profiles."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db
        self._lock = RLock()

    def upsert_profile(
        self,
        *,
        root_domain: str,
        canonical_url: str,
        project_id: str | None = None,
        company_name: str | None = None,
        industry: str | None = None,
        target_audience: str | None = None,
        positioning_summary: str | None = None,
        usps: list[Any] | None = None,
        products_services: dict[str, Any] | None = None,
        brand_identity: dict[str, Any] | None = None,
        contacts: list[Any] | None = None,
        social_links: list[Any] | None = None,
        tech_stack: list[Any] | None = None,
        latest_analysis_id: str | None = None,
    ) -> BusinessProfileRecord:
        """Create or update a BusinessProfile for root_domain without losing historical analyses."""
        normalized_domain = _normalize_domain(root_domain)
        now = datetime.now(timezone.utc)

        usps_json = json.dumps(usps if usps is not None else [], separators=(",", ":"))
        products_json = json.dumps(
            products_services if products_services is not None else {},
            separators=(",", ":"),
        )
        brand_json = json.dumps(
            brand_identity if brand_identity is not None else {},
            separators=(",", ":"),
        )
        contacts_json = json.dumps(
            contacts if contacts is not None else [], separators=(",", ":")
        )
        socials_json = json.dumps(
            social_links if social_links is not None else [], separators=(",", ":")
        )
        tech_json = json.dumps(
            tech_stack if tech_stack is not None else [], separators=(",", ":")
        )

        with self._lock, self._db.session_scope() as session:
            domain_filter = (
                BusinessProfileModel.project_id.is_(None)
                if project_id is None
                else BusinessProfileModel.project_id == project_id
            )
            row = session.scalar(
                select(BusinessProfileModel).where(
                    domain_filter,
                    BusinessProfileModel.root_domain == normalized_domain,
                )
            )
            if row is None:
                row = BusinessProfileModel(
                    profile_id=uuid4().hex,
                    project_id=project_id,
                    root_domain=normalized_domain,
                    canonical_url=canonical_url[:2048],
                    company_name=company_name[:255] if company_name else None,
                    industry=industry[:255] if industry else None,
                    target_audience=target_audience,
                    positioning_summary=positioning_summary,
                    usps_json=usps_json,
                    products_services_json=products_json,
                    brand_identity_json=brand_json,
                    contacts_json=contacts_json,
                    social_links_json=socials_json,
                    tech_stack_json=tech_json,
                    latest_analysis_id=latest_analysis_id,
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
                session.flush()
            else:
                row.canonical_url = canonical_url[:2048]
                if company_name is not None:
                    row.company_name = company_name[:255] if company_name else None
                if industry is not None:
                    row.industry = industry[:255] if industry else None
                if target_audience is not None:
                    row.target_audience = target_audience
                if positioning_summary is not None:
                    row.positioning_summary = positioning_summary
                if usps is not None:
                    row.usps_json = usps_json
                if products_services is not None:
                    row.products_services_json = products_json
                if brand_identity is not None:
                    row.brand_identity_json = brand_json
                if contacts is not None:
                    row.contacts_json = contacts_json
                if social_links is not None:
                    row.social_links_json = socials_json
                if tech_stack is not None:
                    row.tech_stack_json = tech_json
                if latest_analysis_id is not None:
                    row.latest_analysis_id = latest_analysis_id
                row.updated_at = now

            if latest_analysis_id is not None:
                analysis_row = session.get(WebsiteAnalysisModel, latest_analysis_id)
                if analysis_row is not None and analysis_row.business_profile_id is None:
                    analysis_row.business_profile_id = row.profile_id

            session.flush()
            return self._row_to_record(row)

    def get_by_id(self, profile_id: str) -> BusinessProfileRecord | None:
        """Retrieve a BusinessProfile by profile_id."""
        with self._lock, self._db.session_scope() as session:
            row = session.get(BusinessProfileModel, profile_id)
            if row is None:
                return None
            return self._row_to_record(row)

    def get_by_domain(
        self,
        root_domain: str,
        *,
        project_id: str | None = None,
    ) -> BusinessProfileRecord | None:
        """Retrieve a BusinessProfile by normalized root_domain (optionally scoped to project_id)."""
        normalized_domain = _normalize_domain(root_domain)
        with self._lock, self._db.session_scope() as session:
            stmt = select(BusinessProfileModel).where(
                BusinessProfileModel.root_domain == normalized_domain
            )
            if project_id is not None:
                stmt = stmt.where(BusinessProfileModel.project_id == project_id)
            else:
                stmt = stmt.order_by(BusinessProfileModel.updated_at.desc())
            row = session.scalar(stmt)
            if row is None:
                return None
            return self._row_to_record(row)

    def list_profiles(
        self,
        *,
        project_id: str | None = None,
        limit: int = 50,
    ) -> list[BusinessProfileRecord]:
        """List saved business profiles ordered most recently updated first."""
        with self._lock, self._db.session_scope() as session:
            stmt = select(BusinessProfileModel)
            if project_id is not None:
                stmt = stmt.where(BusinessProfileModel.project_id == project_id)
            rows = session.scalars(
                stmt.order_by(BusinessProfileModel.updated_at.desc()).limit(limit)
            ).all()
            return [self._row_to_record(row) for row in rows]

    def list_profile_analyses(
        self,
        profile_id: str,
        *,
        limit: int = 50,
    ) -> list[WebsiteAnalysisSummaryItem]:
        """List historical website analyses linked to a business profile newest-first."""
        with self._lock, self._db.session_scope() as session:
            rows = session.scalars(
                select(WebsiteAnalysisModel)
                .where(WebsiteAnalysisModel.business_profile_id == profile_id)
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

    @staticmethod
    def _row_to_record(row: BusinessProfileModel) -> BusinessProfileRecord:
        return BusinessProfileRecord(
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
