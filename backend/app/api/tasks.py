"""Task planning, approval workflow, and activity feed API routes."""

from fastapi import APIRouter, HTTPException, Request, status

from app.config import Settings
from app.core.executor import ToolExecutor
from app.core.planner import AgentPlanner, PlannerValidationError
from app.core.task_manager import TaskManager, TaskManagerError
from app.llm import OllamaError
from app.schemas.tasks import (
    ActivityListResponse,
    ApproveTaskRequest,
    CancelTaskRequest,
    CreateTaskPlanRequest,
    DashboardSummaryResponse,
    ExecuteTaskRequest,
    ExecutionLogsResponse,
    RejectTaskRequest,
    StepResultsResponse,
    TaskDetailResponse,
    TaskExecutionState,
    TaskListResponse,
    RegisteredToolInfo,
    ToolCatalogResponse,
)
from app.tools.registry import REGISTERED_TOOLS
from app.tools.workspace_tools import (
    WorkspaceListDirArgs,
    WorkspaceListDirResult,
    WorkspaceReadFileArgs,
    WorkspaceReadFileResult,
    WorkspaceSecurityError,
    WorkspaceTools,
    WorkspaceValidationError,
)

tasks_router = APIRouter(prefix="/tasks", tags=["tasks"])
activity_router = APIRouter(tags=["activity"])


@tasks_router.post(
    "/plan",
    response_model=TaskDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_task_plan(
    payload: CreateTaskPlanRequest,
    request: Request,
) -> TaskDetailResponse:
    """Generate a structured execution plan via local Ollama; never auto-executes."""
    settings: Settings = request.app.state.settings
    planner: AgentPlanner = request.app.state.planner
    task_manager: TaskManager = request.app.state.task_manager

    if len(payload.instruction) > settings.chat_max_message_length:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Instruction exceeds maximum allowed length of "
                f"{settings.chat_max_message_length} characters."
            ),
        )

    try:
        draft = await planner.generate_plan(payload.instruction)
    except OllamaError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except PlannerValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=exc.message,
        ) from exc

    return task_manager.create_task_from_draft(payload.instruction, draft)


@tasks_router.get("", response_model=TaskListResponse)
def list_tasks(request: Request) -> TaskListResponse:
    """List all planned tasks ordered newest first."""
    task_manager: TaskManager = request.app.state.task_manager
    return TaskListResponse(tasks=task_manager.list_tasks())


@tasks_router.get("/{task_id}", response_model=TaskDetailResponse)
def get_task(task_id: str, request: Request) -> TaskDetailResponse:
    """Inspect a single planned task and its lifecycle events."""
    task_manager: TaskManager = request.app.state.task_manager
    try:
        return task_manager.get_task(task_id)
    except TaskManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@tasks_router.post("/{task_id}/approve", response_model=TaskDetailResponse)
def approve_task(
    task_id: str,
    payload: ApproveTaskRequest,
    request: Request,
) -> TaskDetailResponse:
    """Explicitly approve a task bound to its exact plan version and arguments."""
    task_manager: TaskManager = request.app.state.task_manager
    try:
        return task_manager.approve_task(
            task_id,
            plan_version=payload.plan_version,
            plan_hash=payload.plan_hash,
            step_arguments=payload.step_arguments,
            comment=payload.comment,
        )
    except TaskManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@tasks_router.post("/{task_id}/reject", response_model=TaskDetailResponse)
def reject_task(
    task_id: str,
    payload: RejectTaskRequest,
    request: Request,
) -> TaskDetailResponse:
    """Reject a task plan version and block execution."""
    task_manager: TaskManager = request.app.state.task_manager
    try:
        return task_manager.reject_task(
            task_id,
            plan_version=payload.plan_version,
            reason=payload.reason,
        )
    except TaskManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@tasks_router.post("/{task_id}/cancel", response_model=TaskDetailResponse)
def cancel_task(
    task_id: str,
    request: Request,
    payload: CancelTaskRequest | None = None,
) -> TaskDetailResponse:
    """Cancel a task and invalidate any previous approval."""
    task_manager: TaskManager = request.app.state.task_manager
    try:
        return task_manager.cancel_task(
            task_id,
            reason=payload.reason if payload is not None else None,
        )
    except TaskManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@tasks_router.post("/{task_id}/execute", response_model=TaskDetailResponse)
async def execute_task(
    task_id: str,
    request: Request,
    payload: ExecuteTaskRequest | None = None,
) -> TaskDetailResponse:
    """Execute an explicitly approved task sequentially via registered tools."""
    executor: ToolExecutor = request.app.state.executor
    try:
        return await executor.execute_task(
            task_id,
            plan_version=payload.plan_version if payload is not None else None,
            plan_hash=payload.plan_hash if payload is not None else None,
            step_arguments=payload.step_arguments if payload is not None else None,
        )
    except TaskManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@tasks_router.get("/{task_id}/execution", response_model=TaskExecutionState)
def get_task_execution(task_id: str, request: Request) -> TaskExecutionState:
    """Return execution state and current step progress for a task."""
    task_manager: TaskManager = request.app.state.task_manager
    try:
        return task_manager.get_execution(task_id)
    except TaskManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@tasks_router.get("/{task_id}/steps", response_model=StepResultsResponse)
def get_task_steps(task_id: str, request: Request) -> StepResultsResponse:
    """Return step-level execution outputs and errors for a task."""
    task_manager: TaskManager = request.app.state.task_manager
    try:
        return task_manager.get_step_results(task_id)
    except TaskManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@tasks_router.get("/{task_id}/logs", response_model=ExecutionLogsResponse)
def get_task_logs(task_id: str, request: Request) -> ExecutionLogsResponse:
    """Return chronological execution log entries for a task."""
    task_manager: TaskManager = request.app.state.task_manager
    try:
        return task_manager.get_execution_logs(task_id)
    except TaskManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@activity_router.get("/activity", response_model=ActivityListResponse)
def list_activity(request: Request) -> ActivityListResponse:
    """Return chronological task and approval lifecycle events."""
    task_manager: TaskManager = request.app.state.task_manager
    return ActivityListResponse(events=task_manager.list_events())


@activity_router.get("/dashboard/summary", response_model=DashboardSummaryResponse)
def get_dashboard_summary(request: Request) -> DashboardSummaryResponse:
    """Return real SQLite task counts and chronological activity events."""
    task_manager: TaskManager = request.app.state.task_manager
    return task_manager.get_dashboard_summary()


@activity_router.get("/tools", response_model=ToolCatalogResponse)
def list_registered_tools() -> ToolCatalogResponse:
    """Return read-only metadata for all registered tools (never executes tools)."""
    return ToolCatalogResponse(
        tools=[
            RegisteredToolInfo(
                name=tool.name,
                description=tool.description,
                risk_level=tool.risk_level,
                operation_mode=tool.operation_mode,
                executable=tool.executable,
                parameters_hint=tool.parameters_hint,
            )
            for tool in REGISTERED_TOOLS.values()
        ]
    )


@activity_router.get("/workspace/list", response_model=WorkspaceListDirResult)
def browse_workspace_dir(
    request: Request,
    path: str = ".",
) -> WorkspaceListDirResult:
    """Read-only workspace directory listing protected by WorkspaceTools."""
    workspace_tools: WorkspaceTools = request.app.state.workspace_tools
    try:
        return workspace_tools.list_dir(WorkspaceListDirArgs(path=path))
    except WorkspaceSecurityError as exc:
        raise HTTPException(status_code=403, detail=exc.message) from exc
    except WorkspaceValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc


@activity_router.get("/workspace/read", response_model=WorkspaceReadFileResult)
def preview_workspace_file(
    path: str,
    request: Request,
) -> WorkspaceReadFileResult:
    """Read-only workspace file preview protected by WorkspaceTools."""
    workspace_tools: WorkspaceTools = request.app.state.workspace_tools
    try:
        return workspace_tools.read_file(WorkspaceReadFileArgs(path=path))
    except WorkspaceSecurityError as exc:
        raise HTTPException(status_code=403, detail=exc.message) from exc
    except WorkspaceValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
