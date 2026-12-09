"""Database backup status and manual backup trigger API routes."""

from fastapi import APIRouter, HTTPException, Request, status

from app.core.backup_scheduler import BackupScheduler, BackupSchedulerError
from app.schemas.backups import BackupListResponse, BackupTriggerResponse

router = APIRouter(prefix="/backups", tags=["backups"])


@router.get("", response_model=BackupListResponse)
def list_backups(request: Request) -> BackupListResponse:
    """List available SQLite backups, last status, and next scheduled backup time."""
    scheduler: BackupScheduler = request.app.state.backup_scheduler
    return scheduler.get_status()


@router.post(
    "",
    response_model=BackupTriggerResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_backup_now(request: Request) -> BackupTriggerResponse:
    """Trigger an immediate WAL-safe SQLite backup (409 if one is already running)."""
    scheduler: BackupScheduler = request.app.state.backup_scheduler
    try:
        return await scheduler.trigger_backup_now()
    except BackupSchedulerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
