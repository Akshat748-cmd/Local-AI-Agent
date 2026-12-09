"""Projects API routes for managing isolated business website projects."""

from fastapi import APIRouter, HTTPException, Query, Request, Response, status

from app.core.project_store import (
    _UNSET,
    ProjectNotFoundError,
    ProjectStore,
    ProjectStoreError,
)
from app.schemas.projects import (
    ProjectCreate,
    ProjectListResponse,
    ProjectRecord,
    ProjectStatus,
    ProjectUpdate,
)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectRecord, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, request: Request) -> ProjectRecord:
    """Create a new active marketing project for a public website URL."""
    store: ProjectStore = request.app.state.project_store
    try:
        return store.create_project(
            name=payload.name,
            website_url=payload.website_url,
            description=payload.description,
            is_own_site=payload.is_own_site,
        )
    except ProjectStoreError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("", response_model=ProjectListResponse)
def list_projects(
    request: Request,
    project_status: ProjectStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
) -> ProjectListResponse:
    """List persisted projects newest first, optionally filtered by status."""
    store: ProjectStore = request.app.state.project_store
    return ProjectListResponse(
        projects=store.list_projects(status=project_status, limit=limit)
    )


@router.get("/{project_id}", response_model=ProjectRecord)
def get_project(project_id: str, request: Request) -> ProjectRecord:
    """Retrieve a single project by project_id."""
    store: ProjectStore = request.app.state.project_store
    project = store.get_project(project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' was not found.",
        )
    return project


@router.patch("/{project_id}", response_model=ProjectRecord)
def update_project(
    project_id: str,
    payload: ProjectUpdate,
    request: Request,
) -> ProjectRecord:
    """Update project name, description, or status. website_url cannot be changed."""
    if "website_url" in payload.model_fields_set or payload.website_url is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="website_url cannot be changed after project creation.",
        )

    store: ProjectStore = request.app.state.project_store
    description_arg = (
        payload.description if "description" in payload.model_fields_set else _UNSET
    )
    try:
        return store.update_project(
            project_id,
            name=payload.name,
            description=description_arg,
            status=payload.status,
            is_own_site=payload.is_own_site,
        )
    except ProjectStoreError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_project(project_id: str, request: Request) -> Response:
    """Soft-delete (archive) a project by setting status='archived'."""
    store: ProjectStore = request.app.state.project_store
    try:
        store.archive_project(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
