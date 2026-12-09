"""Pydantic schemas for structured task planning and human-in-the-loop approvals."""

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

RiskLevel = Literal["low", "medium", "high"]


class TaskStatus(str, Enum):
    """Lifecycle states for planned tasks."""

    DRAFT = "DRAFT"
    PLANNED = "PLANNED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class ApprovalStatus(str, Enum):
    """Explicit human approval state bound to a plan version and arguments."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    INVALIDATED = "INVALIDATED"


class ToolRequirement(BaseModel):
    """Registered tool required by a generated task plan."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(..., min_length=1, max_length=128)
    purpose: str = Field(..., min_length=1, max_length=500)
    risk_level: RiskLevel = "low"
    required_arguments: dict[str, Any] = Field(default_factory=dict)


class PlanStep(BaseModel):
    """Single ordered step inside a structured task execution plan."""

    model_config = ConfigDict(extra="forbid")

    step_number: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(..., min_length=1, max_length=1000)
    tool_name: str | None = Field(default=None, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
    risk_level: RiskLevel = "low"


class TaskPlan(BaseModel):
    """Immutable-versioned task plan requiring explicit human approval."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    plan_version: int = Field(..., ge=1)
    plan_hash: str
    user_instruction: str
    objective: str
    steps: list[PlanStep]
    required_tools: list[ToolRequirement] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    clarification_questions: list[str] = Field(default_factory=list)
    risk_classification: RiskLevel
    status: TaskStatus
    approval_status: ApprovalStatus
    created_at: datetime
    updated_at: datetime
    decision_comment: str | None = None


class TaskEvent(BaseModel):
    """Lifecycle audit event for a task and its approval transitions."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    task_id: str
    event_type: str
    from_status: TaskStatus | None = None
    to_status: TaskStatus
    plan_version: int = Field(..., ge=1)
    detail: str
    timestamp: datetime


class CreateTaskPlanRequest(BaseModel):
    """Request body for POST /api/tasks/plan."""

    model_config = ConfigDict(extra="forbid")

    instruction: str = Field(..., min_length=1, max_length=32000)

    @field_validator("instruction")
    @classmethod
    def validate_instruction(cls, value: str) -> str:
        """Reject empty or whitespace-only task instructions."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Task instruction cannot be empty.")
        return cleaned


class ApproveTaskRequest(BaseModel):
    """Request body for POST /api/tasks/{task_id}/approve."""

    model_config = ConfigDict(extra="forbid")

    plan_version: int = Field(..., ge=1)
    plan_hash: str | None = Field(default=None, min_length=1, max_length=128)
    step_arguments: list[dict[str, Any]] | None = None
    comment: str | None = Field(default=None, max_length=500)


class RejectTaskRequest(BaseModel):
    """Request body for POST /api/tasks/{task_id}/reject."""

    model_config = ConfigDict(extra="forbid")

    plan_version: int = Field(..., ge=1)
    reason: str | None = Field(default=None, max_length=500)


class CancelTaskRequest(BaseModel):
    """Request body for POST /api/tasks/{task_id}/cancel."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)


StepExecutionStatus = Literal["PENDING", "RUNNING", "COMPLETED", "FAILED", "NEEDS_REVIEW"]


class StepExecutionResult(BaseModel):
    """Execution status and structured output for a single plan step."""

    model_config = ConfigDict(extra="forbid")

    step_number: int = Field(..., ge=1)
    title: str
    tool_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    status: StepExecutionStatus = "PENDING"
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: int | None = None
    output: dict[str, Any] | None = None
    error: str | None = None


class ExecutionLogEntry(BaseModel):
    """Structured execution log entry for a task run."""

    model_config = ConfigDict(extra="forbid")

    log_id: str
    task_id: str
    plan_version: int = Field(..., ge=1)
    step_number: int | None = None
    level: Literal["INFO", "WARNING", "ERROR"]
    event: str
    message: str
    timestamp: datetime


class TaskExecutionState(BaseModel):
    """Execution progress and step results for an approved task."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    plan_version: int = Field(..., ge=1)
    plan_hash: str
    status: TaskStatus
    current_step_number: int | None = None
    total_steps: int = Field(..., ge=0)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    step_results: list[StepExecutionResult] = Field(default_factory=list)
    error: str | None = None


class ExecuteTaskRequest(BaseModel):
    """Optional verification body for POST /api/tasks/{task_id}/execute."""

    model_config = ConfigDict(extra="forbid")

    plan_version: int | None = Field(default=None, ge=1)
    plan_hash: str | None = Field(default=None, min_length=1, max_length=128)
    step_arguments: list[dict[str, Any]] | None = None


class StepResultsResponse(BaseModel):
    """Step-level execution results for a task."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    plan_version: int = Field(..., ge=1)
    status: TaskStatus
    steps: list[StepExecutionResult]


class ExecutionLogsResponse(BaseModel):
    """Execution logs for a task."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    logs: list[ExecutionLogEntry]


class TaskDetailResponse(BaseModel):
    """Detailed task plan with lifecycle history and backend-computed execution eligibility."""

    model_config = ConfigDict(extra="forbid")

    plan: TaskPlan
    events: list[TaskEvent]
    execution_eligible: bool
    execution: TaskExecutionState | None = None


class TaskListResponse(BaseModel):
    """List of planned tasks."""

    model_config = ConfigDict(extra="forbid")

    tasks: list[TaskPlan]


class ActivityListResponse(BaseModel):
    """Chronological task lifecycle events."""

    model_config = ConfigDict(extra="forbid")

    events: list[TaskEvent]


class DashboardSummaryResponse(BaseModel):
    """Database-driven overview statistics and recent persisted lifecycle events."""

    model_config = ConfigDict(extra="forbid")

    total_tasks: int = Field(..., ge=0)
    completed_tasks: int = Field(..., ge=0)
    pending_approvals: int = Field(..., ge=0)
    recent_activity: list[TaskEvent]


class RegisteredToolInfo(BaseModel):
    """Read-only metadata describing a registered tool in the catalog."""

    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    risk_level: RiskLevel
    operation_mode: Literal["read_only", "write"]
    executable: bool
    parameters_hint: str


class ToolCatalogResponse(BaseModel):
    """Read-only registered tool catalog."""

    model_config = ConfigDict(extra="forbid")

    tools: list[RegisteredToolInfo]
