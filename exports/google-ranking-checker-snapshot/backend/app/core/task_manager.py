"""SQLite-backed task lifecycle manager, approval enforcement, and startup recovery."""

import copy
from datetime import datetime, timezone
import hashlib
import json
from threading import RLock
from typing import Any, Literal
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.planner import GeneratedPlanDraft
from app.database.engine import DatabaseManager
from app.database.models import (
    ApprovalModel,
    ArtifactModel,
    ExecutionLogModel,
    ExecutionRunModel,
    PlanStepModel,
    PlanVersionModel,
    StepExecutionResultModel,
    TaskEventModel,
    TaskModel,
)
from app.schemas.tasks import (
    ApprovalStatus,
    DashboardSummaryResponse,
    ExecutionLogEntry,
    ExecutionLogsResponse,
    PlanStep,
    RiskLevel,
    StepExecutionResult,
    StepResultsResponse,
    TaskDetailResponse,
    TaskEvent,
    TaskExecutionState,
    TaskPlan,
    TaskStatus,
    ToolRequirement,
)

logger = get_logger(__name__)


class TaskManagerError(Exception):
    """Base error raised for invalid task, approval, or execution state transitions."""

    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class TaskNotFoundError(TaskManagerError):
    """Raised when a task ID does not exist."""

    def __init__(self, task_id: str) -> None:
        super().__init__(f"Task '{task_id}' was not found.", status_code=404)


class ApprovalConflictError(TaskManagerError):
    """Raised when an approval, rejection, cancellation, or execution violates workflow rules."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)


class UnauthorizedExecutionError(TaskManagerError):
    """Raised whenever execution is attempted without a valid version-bound approval."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=403)


def canonicalize_json(payload: Any) -> str:
    """Serialize data deterministically for cryptographic plan/argument binding."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def compute_plan_hash(
    *,
    plan_version: int,
    objective: str,
    steps: list[PlanStep],
    required_tools: list[ToolRequirement],
) -> str:
    """Compute SHA-256 digest binding approval to exact version, steps, and arguments."""
    canonical_payload = {
        "plan_version": plan_version,
        "objective": objective,
        "steps": [step.model_dump(mode="json") for step in steps],
        "required_tools": [tool.model_dump(mode="json") for tool in required_tools],
    }
    return hashlib.sha256(canonicalize_json(canonical_payload).encode("utf-8")).hexdigest()


class TaskManager:
    """SQLite-backed task, approval, execution, and startup-recovery state machine."""

    def __init__(self, db: DatabaseManager | None = None) -> None:
        self._lock = RLock()
        self._db = db or DatabaseManager(":memory:")

    @property
    def db(self) -> DatabaseManager:
        """Expose DatabaseManager for lifecycle management and testing."""
        return self._db

    def _record_event(
        self,
        session: Session,
        *,
        task_id: str,
        event_type: str,
        from_status: TaskStatus | None,
        to_status: TaskStatus,
        plan_version: int,
        detail: str,
        timestamp: datetime | None = None,
    ) -> TaskEventModel:
        row = TaskEventModel(
            event_id=uuid4().hex,
            task_id=task_id,
            event_type=event_type,
            from_status=from_status.value if from_status is not None else None,
            to_status=to_status.value,
            plan_version=plan_version,
            detail=detail,
            timestamp=timestamp or datetime.now(timezone.utc),
        )
        session.add(row)
        return row

    def _record_execution_log(
        self,
        session: Session,
        *,
        task_id: str,
        plan_version: int,
        event: str,
        message: str,
        run_id: str | None = None,
        level: Literal["INFO", "WARNING", "ERROR"] = "INFO",
        step_number: int | None = None,
        timestamp: datetime | None = None,
    ) -> ExecutionLogModel:
        row = ExecutionLogModel(
            log_id=uuid4().hex,
            run_id=run_id,
            task_id=task_id,
            plan_version=plan_version,
            step_number=step_number,
            level=level,
            event=event,
            message=message,
            timestamp=timestamp or datetime.now(timezone.utc),
        )
        session.add(row)
        return row

    def _load_plan_version_row(
        self,
        session: Session,
        task_id: str,
        plan_version: int,
    ) -> PlanVersionModel:
        pv = session.scalar(
            select(PlanVersionModel).where(
                PlanVersionModel.task_id == task_id,
                PlanVersionModel.plan_version == plan_version,
            )
        )
        if pv is None:
            raise ApprovalConflictError(
                f"Plan version {plan_version} for task '{task_id}' is missing."
            )
        return pv

    def _load_steps_for_version(
        self,
        session: Session,
        plan_version_id: int,
    ) -> list[PlanStep]:
        rows = session.scalars(
            select(PlanStepModel)
            .where(PlanStepModel.plan_version_id == plan_version_id)
            .order_by(PlanStepModel.step_number.asc())
        ).all()
        return [
            PlanStep(
                step_number=row.step_number,
                title=row.title,
                description=row.description,
                tool_name=row.tool_name,
                arguments=json.loads(row.arguments_json),
                risk_level=row.risk_level,  # type: ignore[arg-type]
            )
            for row in rows
        ]

    def _to_task_plan(self, session: Session, task_row: TaskModel) -> TaskPlan:
        pv = self._load_plan_version_row(
            session, task_row.task_id, task_row.current_plan_version
        )
        steps = self._load_steps_for_version(session, pv.id)
        required_tools = [
            ToolRequirement.model_validate(item)
            for item in json.loads(pv.required_tools_json)
        ]
        missing_info = list(json.loads(pv.missing_information_json))
        clarification_questions = list(json.loads(pv.clarification_questions_json))

        return TaskPlan(
            task_id=task_row.task_id,
            plan_version=task_row.current_plan_version,
            plan_hash=task_row.current_plan_hash,
            user_instruction=task_row.user_instruction,
            objective=task_row.objective,
            steps=steps,
            required_tools=required_tools,
            missing_information=missing_info,
            clarification_questions=clarification_questions,
            risk_classification=task_row.risk_classification,  # type: ignore[arg-type]
            status=TaskStatus(task_row.status),
            approval_status=ApprovalStatus(task_row.approval_status),
            created_at=task_row.created_at,
            updated_at=task_row.updated_at,
            decision_comment=task_row.decision_comment,
        )

    def _to_execution_state(
        self,
        session: Session,
        run_row: ExecutionRunModel,
    ) -> TaskExecutionState:
        step_rows = session.scalars(
            select(StepExecutionResultModel)
            .where(StepExecutionResultModel.run_id == run_row.run_id)
            .order_by(StepExecutionResultModel.step_number.asc())
        ).all()
        step_results = [
            StepExecutionResult(
                step_number=sr.step_number,
                title=sr.title,
                tool_name=sr.tool_name,
                arguments=json.loads(sr.arguments_json),
                status=sr.status,  # type: ignore[arg-type]
                started_at=sr.started_at,
                completed_at=sr.completed_at,
                duration_ms=sr.duration_ms,
                output=json.loads(sr.output_json) if sr.output_json is not None else None,
                error=sr.error,
            )
            for sr in step_rows
        ]
        return TaskExecutionState(
            task_id=run_row.task_id,
            plan_version=run_row.plan_version,
            plan_hash=run_row.plan_hash,
            status=TaskStatus(run_row.status),
            current_step_number=run_row.current_step_number,
            total_steps=run_row.total_steps,
            started_at=run_row.started_at,
            completed_at=run_row.completed_at,
            step_results=step_results,
            error=run_row.error,
        )

    def _is_execution_eligible(self, session: Session, task: TaskPlan) -> bool:
        if task.status != TaskStatus.APPROVED or task.approval_status != ApprovalStatus.APPROVED:
            return False

        existing_run = session.scalar(
            select(ExecutionRunModel).where(
                ExecutionRunModel.task_id == task.task_id,
                ExecutionRunModel.plan_version == task.plan_version,
            )
        )
        if existing_run is not None:
            return False

        approval = session.scalar(
            select(ApprovalModel).where(
                ApprovalModel.task_id == task.task_id,
                ApprovalModel.plan_version == task.plan_version,
                ApprovalModel.is_active.is_(True),
            )
        )
        if approval is None or approval.decision != ApprovalStatus.APPROVED.value:
            return False

        current_hash = compute_plan_hash(
            plan_version=task.plan_version,
            objective=task.objective,
            steps=task.steps,
            required_tools=task.required_tools,
        )
        if approval.plan_hash != task.plan_hash or current_hash != approval.plan_hash:
            return False

        current_args = [step.arguments for step in task.steps]
        return approval.approved_step_arguments_json == canonicalize_json(current_args)

    def _build_detail(self, session: Session, task_row: TaskModel) -> TaskDetailResponse:
        task = self._to_task_plan(session, task_row)
        event_rows = session.scalars(
            select(TaskEventModel)
            .where(TaskEventModel.task_id == task.task_id)
            .order_by(TaskEventModel.timestamp.desc())
        ).all()
        events = [
            TaskEvent(
                event_id=ev.event_id,
                task_id=ev.task_id,
                event_type=ev.event_type,
                from_status=TaskStatus(ev.from_status) if ev.from_status else None,
                to_status=TaskStatus(ev.to_status),
                plan_version=ev.plan_version,
                detail=ev.detail,
                timestamp=ev.timestamp,
            )
            for ev in event_rows
        ]
        run_row = session.scalar(
            select(ExecutionRunModel)
            .where(ExecutionRunModel.task_id == task.task_id)
            .order_by(ExecutionRunModel.plan_version.desc())
        )
        execution = self._to_execution_state(session, run_row) if run_row is not None else None
        return TaskDetailResponse(
            plan=task,
            events=events,
            execution_eligible=self._is_execution_eligible(session, task),
            execution=execution,
        )

    def _persist_plan_version(
        self,
        session: Session,
        *,
        task_id: str,
        plan_version: int,
        plan_hash: str,
        objective: str,
        steps: list[PlanStep],
        required_tools: list[ToolRequirement],
        missing_information: list[str],
        clarification_questions: list[str],
        risk_classification: RiskLevel,
        created_at: datetime,
    ) -> PlanVersionModel:
        pv = PlanVersionModel(
            task_id=task_id,
            plan_version=plan_version,
            plan_hash=plan_hash,
            objective=objective,
            required_tools_json=canonicalize_json(
                [tool.model_dump(mode="json") for tool in required_tools]
            ),
            missing_information_json=canonicalize_json(missing_information),
            clarification_questions_json=canonicalize_json(clarification_questions),
            risk_classification=risk_classification,
            created_at=created_at,
        )
        session.add(pv)
        session.flush()

        for step in steps:
            session.add(
                PlanStepModel(
                    plan_version_id=pv.id,
                    task_id=task_id,
                    step_number=step.step_number,
                    title=step.title,
                    description=step.description,
                    tool_name=step.tool_name,
                    arguments_json=canonicalize_json(step.arguments),
                    risk_level=step.risk_level,
                )
            )
        return pv

    def create_task_from_draft(
        self,
        instruction: str,
        draft: GeneratedPlanDraft,
        *,
        conversation_id: str | None = None,
    ) -> TaskDetailResponse:
        """Persist a new task plan in AWAITING_APPROVAL or NEEDS_REVIEW; never auto-approve."""
        now = datetime.now(timezone.utc)
        task_id = uuid4().hex
        plan_version = 1
        plan_hash = compute_plan_hash(
            plan_version=plan_version,
            objective=draft.objective,
            steps=draft.steps,
            required_tools=draft.required_tools,
        )
        target_status = (
            TaskStatus.NEEDS_REVIEW if draft.needs_review else TaskStatus.AWAITING_APPROVAL
        )

        with self._lock, self._db.session_scope() as session:
            task_row = TaskModel(
                task_id=task_id,
                conversation_id=conversation_id,
                current_plan_version=plan_version,
                current_plan_hash=plan_hash,
                user_instruction=instruction,
                objective=draft.objective,
                risk_classification=draft.risk_classification,
                status=target_status.value,
                approval_status=ApprovalStatus.PENDING.value,
                created_at=now,
                updated_at=now,
            )
            session.add(task_row)
            session.flush()

            self._persist_plan_version(
                session,
                task_id=task_id,
                plan_version=plan_version,
                plan_hash=plan_hash,
                objective=draft.objective,
                steps=draft.steps,
                required_tools=draft.required_tools,
                missing_information=draft.missing_information,
                clarification_questions=draft.clarification_questions,
                risk_classification=draft.risk_classification,
                created_at=now,
            )

            self._record_event(
                session,
                task_id=task_id,
                event_type="task_created",
                from_status=None,
                to_status=TaskStatus.DRAFT,
                plan_version=plan_version,
                detail="Task created from user instruction.",
                timestamp=now,
            )
            self._record_event(
                session,
                task_id=task_id,
                event_type="plan_generated",
                from_status=TaskStatus.DRAFT,
                to_status=TaskStatus.PLANNED,
                plan_version=plan_version,
                detail=f"Plan v{plan_version} generated by {draft.model_name}.",
                timestamp=now,
            )
            if draft.needs_review:
                self._record_event(
                    session,
                    task_id=task_id,
                    event_type="clarification_needed",
                    from_status=TaskStatus.PLANNED,
                    to_status=TaskStatus.NEEDS_REVIEW,
                    plan_version=plan_version,
                    detail="Plan requires user clarification before approval.",
                    timestamp=now,
                )
            else:
                self._record_event(
                    session,
                    task_id=task_id,
                    event_type="approval_requested",
                    from_status=TaskStatus.PLANNED,
                    to_status=TaskStatus.AWAITING_APPROVAL,
                    plan_version=plan_version,
                    detail=f"Plan v{plan_version} requires explicit human approval.",
                    timestamp=now,
                )

            session.flush()
            logger.info(
                "Task plan persisted",
                extra={
                    "task_id": task_id,
                    "plan_version": plan_version,
                    "status": target_status.value,
                    "risk": draft.risk_classification,
                },
            )
            return self._build_detail(session, task_row)

    def list_tasks(self) -> list[TaskPlan]:
        """Return all persisted tasks ordered newest first."""
        with self._lock, self._db.session_scope() as session:
            rows = session.scalars(
                select(TaskModel).order_by(TaskModel.created_at.desc())
            ).all()
            return [self._to_task_plan(session, row) for row in rows]

    def get_task(self, task_id: str) -> TaskDetailResponse:
        """Return persisted task details, lifecycle events, and execution state."""
        with self._lock, self._db.session_scope() as session:
            row = session.get(TaskModel, task_id)
            if row is None:
                raise TaskNotFoundError(task_id)
            return self._build_detail(session, row)

    def list_events(self, task_id: str | None = None, *, limit: int | None = None) -> list[TaskEvent]:
        """Return persisted lifecycle events ordered newest first."""
        with self._lock, self._db.session_scope() as session:
            stmt = select(TaskEventModel)
            if task_id is not None:
                stmt = stmt.where(TaskEventModel.task_id == task_id)
            stmt = stmt.order_by(TaskEventModel.timestamp.desc())
            if limit is not None:
                stmt = stmt.limit(limit)
            rows = session.scalars(stmt).all()
            return [
                TaskEvent(
                    event_id=ev.event_id,
                    task_id=ev.task_id,
                    event_type=ev.event_type,
                    from_status=TaskStatus(ev.from_status) if ev.from_status else None,
                    to_status=TaskStatus(ev.to_status),
                    plan_version=ev.plan_version,
                    detail=ev.detail,
                    timestamp=ev.timestamp,
                )
                for ev in rows
            ]

    def get_dashboard_summary(self, *, activity_limit: int = 10) -> DashboardSummaryResponse:
        """Return real SQLite aggregate task counts and newest persisted lifecycle events."""
        with self._lock, self._db.session_scope() as session:
            total_tasks = (
                session.scalar(select(func.count(TaskModel.task_id))) or 0
            )
            completed_tasks = (
                session.scalar(
                    select(func.count(TaskModel.task_id)).where(
                        TaskModel.status == "COMPLETED"
                    )
                )
                or 0
            )
            pending_approvals = (
                session.scalar(
                    select(func.count(TaskModel.task_id)).where(
                        TaskModel.status == "AWAITING_APPROVAL"
                    )
                )
                or 0
            )
            event_rows = session.scalars(
                select(TaskEventModel)
                .order_by(TaskEventModel.timestamp.desc())
                .limit(activity_limit)
            ).all()
            recent_activity = [
                TaskEvent(
                    event_id=ev.event_id,
                    task_id=ev.task_id,
                    event_type=ev.event_type,
                    from_status=TaskStatus(ev.from_status) if ev.from_status else None,
                    to_status=TaskStatus(ev.to_status),
                    plan_version=ev.plan_version,
                    detail=ev.detail,
                    timestamp=ev.timestamp,
                )
                for ev in event_rows
            ]
            return DashboardSummaryResponse(
                total_tasks=total_tasks,
                completed_tasks=completed_tasks,
                pending_approvals=pending_approvals,
                recent_activity=recent_activity,
            )

    def approve_task(
        self,
        task_id: str,
        *,
        plan_version: int,
        plan_hash: str | None = None,
        step_arguments: list[dict[str, Any]] | None = None,
        comment: str | None = None,
    ) -> TaskDetailResponse:
        """Persist explicit approval bound strictly to exact plan_version and arguments."""
        with self._lock, self._db.session_scope() as session:
            task_row = session.get(TaskModel, task_id)
            if task_row is None:
                raise TaskNotFoundError(task_id)

            current_status = TaskStatus(task_row.status)
            current_approval = ApprovalStatus(task_row.approval_status)

            if current_status == TaskStatus.APPROVED or current_approval == ApprovalStatus.APPROVED:
                raise ApprovalConflictError(
                    f"Task '{task_id}' plan v{task_row.current_plan_version} is already approved."
                )

            if current_status in {
                TaskStatus.REJECTED,
                TaskStatus.CANCELLED,
                TaskStatus.COMPLETED,
                TaskStatus.FAILED,
                TaskStatus.RUNNING,
            }:
                raise ApprovalConflictError(
                    f"Task '{task_id}' in state {current_status.value} cannot be approved."
                )

            if current_status == TaskStatus.NEEDS_REVIEW:
                raise ApprovalConflictError(
                    f"Task '{task_id}' needs review/clarification before it can be approved."
                )

            if plan_version != task_row.current_plan_version:
                raise ApprovalConflictError(
                    f"Stale plan version {plan_version}; current plan version is {task_row.current_plan_version}."
                )

            task = self._to_task_plan(session, task_row)
            current_hash = compute_plan_hash(
                plan_version=task.plan_version,
                objective=task.objective,
                steps=task.steps,
                required_tools=task.required_tools,
            )
            if current_hash != task.plan_hash:
                raise ApprovalConflictError("Plan integrity mismatch; approval invalidated.")

            if plan_hash is not None and plan_hash != current_hash:
                raise ApprovalConflictError(
                    "Plan hash mismatch; plan or step arguments changed since review."
                )

            current_step_args = [copy.deepcopy(step.arguments) for step in task.steps]
            canonical_args_json = canonicalize_json(current_step_args)
            if step_arguments is not None and canonicalize_json(step_arguments) != canonical_args_json:
                raise ApprovalConflictError(
                    "Step arguments mismatch; approval is bound to exact step arguments."
                )

            now = datetime.now(timezone.utc)
            clean_comment = comment.strip() if comment and comment.strip() else None

            try:
                session.add(
                    ApprovalModel(
                        approval_id=uuid4().hex,
                        task_id=task_id,
                        plan_version=task.plan_version,
                        plan_hash=current_hash,
                        approved_step_arguments_json=canonical_args_json,
                        decision=ApprovalStatus.APPROVED.value,
                        comment=clean_comment,
                        is_active=True,
                        decided_at=now,
                    )
                )
                session.flush()
            except IntegrityError as exc:
                raise ApprovalConflictError(
                    f"Duplicate approval record for task '{task_id}' plan v{task.plan_version}."
                ) from exc

            task_row.status = TaskStatus.APPROVED.value
            task_row.approval_status = ApprovalStatus.APPROVED.value
            task_row.updated_at = now
            task_row.decision_comment = clean_comment

            self._record_event(
                session,
                task_id=task_id,
                event_type="plan_approved",
                from_status=current_status,
                to_status=TaskStatus.APPROVED,
                plan_version=task.plan_version,
                detail=f"Plan v{task.plan_version} explicitly approved by user.",
                timestamp=now,
            )
            session.flush()
            logger.info(
                "Task plan approved",
                extra={"task_id": task_id, "plan_version": task.plan_version},
            )
            return self._build_detail(session, task_row)

    def reject_task(
        self,
        task_id: str,
        *,
        plan_version: int,
        reason: str | None = None,
    ) -> TaskDetailResponse:
        """Persist explicit rejection of a plan version and prevent execution."""
        with self._lock, self._db.session_scope() as session:
            task_row = session.get(TaskModel, task_id)
            if task_row is None:
                raise TaskNotFoundError(task_id)

            current_status = TaskStatus(task_row.status)
            if current_status in {TaskStatus.CANCELLED, TaskStatus.COMPLETED, TaskStatus.RUNNING}:
                raise ApprovalConflictError(
                    f"Task '{task_id}' in state {current_status.value} cannot be rejected."
                )

            if current_status == TaskStatus.REJECTED:
                raise ApprovalConflictError(f"Task '{task_id}' is already rejected.")

            if plan_version != task_row.current_plan_version:
                raise ApprovalConflictError(
                    f"Stale plan version {plan_version}; current plan version is {task_row.current_plan_version}."
                )

            now = datetime.now(timezone.utc)
            clean_reason = reason.strip() if reason and reason.strip() else None

            existing_approvals = session.scalars(
                select(ApprovalModel).where(ApprovalModel.task_id == task_id)
            ).all()
            for app_row in existing_approvals:
                app_row.is_active = False

            task = self._to_task_plan(session, task_row)
            existing_ver_approval = session.scalar(
                select(ApprovalModel).where(
                    ApprovalModel.task_id == task_id,
                    ApprovalModel.plan_version == plan_version,
                )
            )
            if existing_ver_approval is not None:
                existing_ver_approval.decision = ApprovalStatus.REJECTED.value
                existing_ver_approval.is_active = False
                existing_ver_approval.comment = clean_reason
                existing_ver_approval.decided_at = now
            else:
                session.add(
                    ApprovalModel(
                        approval_id=uuid4().hex,
                        task_id=task_id,
                        plan_version=plan_version,
                        plan_hash=task.plan_hash,
                        approved_step_arguments_json=canonicalize_json(
                            [step.arguments for step in task.steps]
                        ),
                        decision=ApprovalStatus.REJECTED.value,
                        comment=clean_reason,
                        is_active=False,
                        decided_at=now,
                    )
                )

            task_row.status = TaskStatus.REJECTED.value
            task_row.approval_status = ApprovalStatus.REJECTED.value
            task_row.updated_at = now
            task_row.decision_comment = clean_reason

            detail_msg = f"Plan v{plan_version} rejected by user."
            if clean_reason:
                detail_msg = f"{detail_msg} Reason: {clean_reason}"

            self._record_event(
                session,
                task_id=task_id,
                event_type="plan_rejected",
                from_status=current_status,
                to_status=TaskStatus.REJECTED,
                plan_version=plan_version,
                detail=detail_msg,
                timestamp=now,
            )
            session.flush()
            logger.info(
                "Task plan rejected",
                extra={"task_id": task_id, "plan_version": plan_version},
            )
            return self._build_detail(session, task_row)

    def cancel_task(
        self,
        task_id: str,
        *,
        reason: str | None = None,
    ) -> TaskDetailResponse:
        """Cancel a task and invalidate any prior persisted approval."""
        with self._lock, self._db.session_scope() as session:
            task_row = session.get(TaskModel, task_id)
            if task_row is None:
                raise TaskNotFoundError(task_id)

            current_status = TaskStatus(task_row.status)
            if current_status in {TaskStatus.CANCELLED, TaskStatus.COMPLETED, TaskStatus.RUNNING}:
                raise ApprovalConflictError(
                    f"Task '{task_id}' in state {current_status.value} cannot be cancelled."
                )

            now = datetime.now(timezone.utc)
            clean_reason = reason.strip() if reason and reason.strip() else None

            approvals = session.scalars(
                select(ApprovalModel).where(ApprovalModel.task_id == task_id)
            ).all()
            for app_row in approvals:
                app_row.is_active = False
                if app_row.decision == ApprovalStatus.APPROVED.value:
                    app_row.decision = ApprovalStatus.INVALIDATED.value

            task_row.status = TaskStatus.CANCELLED.value
            task_row.approval_status = ApprovalStatus.INVALIDATED.value
            task_row.updated_at = now
            task_row.decision_comment = clean_reason

            detail_msg = f"Task cancelled from state {current_status.value}."
            if clean_reason:
                detail_msg = f"{detail_msg} Reason: {clean_reason}"

            self._record_event(
                session,
                task_id=task_id,
                event_type="task_cancelled",
                from_status=current_status,
                to_status=TaskStatus.CANCELLED,
                plan_version=task_row.current_plan_version,
                detail=detail_msg,
                timestamp=now,
            )
            session.flush()
            logger.info("Task cancelled", extra={"task_id": task_id})
            return self._build_detail(session, task_row)

    def modify_plan(
        self,
        task_id: str,
        *,
        objective: str | None = None,
        steps: list[PlanStep] | None = None,
        required_tools: list[ToolRequirement] | None = None,
        risk_classification: RiskLevel | None = None,
        reason: str = "Plan or step arguments modified",
    ) -> TaskDetailResponse:
        """Revise a plan/arguments, increment version, and invalidate prior persisted approval."""
        with self._lock, self._db.session_scope() as session:
            task_row = session.get(TaskModel, task_id)
            if task_row is None:
                raise TaskNotFoundError(task_id)

            current_status = TaskStatus(task_row.status)
            if current_status in {TaskStatus.CANCELLED, TaskStatus.COMPLETED, TaskStatus.RUNNING}:
                raise ApprovalConflictError(
                    f"Task '{task_id}' in state {current_status.value} cannot be modified."
                )

            current_plan = self._to_task_plan(session, task_row)
            was_approved = task_row.approval_status == ApprovalStatus.APPROVED.value

            approvals = session.scalars(
                select(ApprovalModel).where(ApprovalModel.task_id == task_id)
            ).all()
            for app_row in approvals:
                if app_row.is_active or app_row.decision == ApprovalStatus.APPROVED.value:
                    was_approved = True
                app_row.is_active = False
                if app_row.decision == ApprovalStatus.APPROVED.value:
                    app_row.decision = ApprovalStatus.INVALIDATED.value

            now = datetime.now(timezone.utc)
            new_version = task_row.current_plan_version + 1
            new_objective = objective or current_plan.objective
            new_steps = steps if steps is not None else current_plan.steps
            new_tools = (
                required_tools if required_tools is not None else current_plan.required_tools
            )
            new_risk = risk_classification or current_plan.risk_classification
            new_hash = compute_plan_hash(
                plan_version=new_version,
                objective=new_objective,
                steps=new_steps,
                required_tools=new_tools,
            )

            self._persist_plan_version(
                session,
                task_id=task_id,
                plan_version=new_version,
                plan_hash=new_hash,
                objective=new_objective,
                steps=new_steps,
                required_tools=new_tools,
                missing_information=current_plan.missing_information,
                clarification_questions=current_plan.clarification_questions,
                risk_classification=new_risk,
                created_at=now,
            )

            task_row.current_plan_version = new_version
            task_row.current_plan_hash = new_hash
            task_row.objective = new_objective
            task_row.risk_classification = new_risk
            task_row.status = TaskStatus.AWAITING_APPROVAL.value
            task_row.approval_status = ApprovalStatus.PENDING.value
            task_row.updated_at = now
            task_row.decision_comment = None

            if was_approved:
                self._record_event(
                    session,
                    task_id=task_id,
                    event_type="approval_invalidated",
                    from_status=current_status,
                    to_status=TaskStatus.AWAITING_APPROVAL,
                    plan_version=new_version,
                    detail=f"Previous approval invalidated: {reason}.",
                    timestamp=now,
                )

            self._record_event(
                session,
                task_id=task_id,
                event_type="plan_updated",
                from_status=current_status,
                to_status=TaskStatus.AWAITING_APPROVAL,
                plan_version=new_version,
                detail=f"Plan updated to v{new_version}; re-approval required.",
                timestamp=now,
            )
            session.flush()
            return self._build_detail(session, task_row)

    def assert_execution_authorized(self, task_id: str) -> TaskPlan:
        """Backend execution gate verifying persisted version and argument hash approval."""
        with self._lock, self._db.session_scope() as session:
            task_row = session.get(TaskModel, task_id)
            if task_row is None:
                raise TaskNotFoundError(task_id)

            task = self._to_task_plan(session, task_row)
            if not self._is_execution_eligible(session, task):
                self._record_event(
                    session,
                    task_id=task_id,
                    event_type="execution_blocked",
                    from_status=task.status,
                    to_status=task.status,
                    plan_version=task.plan_version,
                    detail=(
                        f"Blocked unauthorized execution attempt in state "
                        f"{task.status.value} (approval={task.approval_status.value})."
                    ),
                )
                session.flush()
                raise UnauthorizedExecutionError(
                    f"Task '{task_id}' is not authorized for execution "
                    f"(status={task.status.value}, approval={task.approval_status.value})."
                )
            return task

    def begin_execution(
        self,
        task_id: str,
        *,
        plan_version: int | None = None,
        plan_hash: str | None = None,
        step_arguments: list[dict[str, Any]] | None = None,
    ) -> tuple[TaskPlan, TaskExecutionState]:
        """Atomically verify persisted approval and transition APPROVED -> RUNNING."""
        with self._lock, self._db.session_scope() as session:
            task_row = session.get(TaskModel, task_id)
            if task_row is None:
                raise TaskNotFoundError(task_id)

            current_status = TaskStatus(task_row.status)
            existing_run = session.scalar(
                select(ExecutionRunModel).where(
                    ExecutionRunModel.task_id == task_id,
                    ExecutionRunModel.plan_version == task_row.current_plan_version,
                )
            )
            if (
                current_status in {TaskStatus.RUNNING, TaskStatus.COMPLETED}
                or existing_run is not None
            ):
                self._record_event(
                    session,
                    task_id=task_id,
                    event_type="execution_blocked",
                    from_status=current_status,
                    to_status=current_status,
                    plan_version=task_row.current_plan_version,
                    detail="Blocked duplicate execution request.",
                )
                session.flush()
                raise ApprovalConflictError(
                    f"Task '{task_id}' has already started or completed execution."
                )

            task = self._to_task_plan(session, task_row)
            if not self._is_execution_eligible(session, task):
                self._record_event(
                    session,
                    task_id=task_id,
                    event_type="execution_blocked",
                    from_status=task.status,
                    to_status=task.status,
                    plan_version=task.plan_version,
                    detail=(
                        f"Blocked unauthorized execution attempt in state "
                        f"{task.status.value} (approval={task.approval_status.value})."
                    ),
                )
                session.flush()
                raise UnauthorizedExecutionError(
                    f"Task '{task_id}' is not authorized for execution "
                    f"(status={task.status.value}, approval={task.approval_status.value})."
                )

            if plan_version is not None and plan_version != task.plan_version:
                raise ApprovalConflictError(
                    f"Stale execution plan_version {plan_version}; "
                    f"approved version is {task.plan_version}."
                )

            if plan_hash is not None and plan_hash != task.plan_hash:
                raise ApprovalConflictError(
                    "Plan hash mismatch; approved plan differs from requested execution."
                )

            if step_arguments is not None:
                current_args = [step.arguments for step in task.steps]
                if canonicalize_json(step_arguments) != canonicalize_json(current_args):
                    raise ApprovalConflictError(
                        "Step arguments mismatch; execution is bound to exact approved arguments."
                    )

            now = datetime.now(timezone.utc)
            run_id = uuid4().hex
            task_row.status = TaskStatus.RUNNING.value
            task_row.updated_at = now

            run_row = ExecutionRunModel(
                run_id=run_id,
                task_id=task_id,
                plan_version=task.plan_version,
                plan_hash=task.plan_hash,
                status=TaskStatus.RUNNING.value,
                current_step_number=task.steps[0].step_number if task.steps else None,
                total_steps=len(task.steps),
                started_at=now,
            )
            try:
                session.add(run_row)
                session.flush()
            except IntegrityError as exc:
                raise ApprovalConflictError(
                    f"Duplicate execution run for task '{task_id}' plan v{task.plan_version}."
                ) from exc

            for step in task.steps:
                session.add(
                    StepExecutionResultModel(
                        run_id=run_id,
                        task_id=task_id,
                        plan_version=task.plan_version,
                        step_number=step.step_number,
                        title=step.title,
                        tool_name=step.tool_name,
                        arguments_json=canonicalize_json(step.arguments),
                        status="PENDING",
                    )
                )

            self._record_event(
                session,
                task_id=task_id,
                event_type="execution_started",
                from_status=TaskStatus.APPROVED,
                to_status=TaskStatus.RUNNING,
                plan_version=task.plan_version,
                detail=f"Started execution of approved plan v{task.plan_version}.",
                timestamp=now,
            )
            self._record_execution_log(
                session,
                run_id=run_id,
                task_id=task_id,
                plan_version=task.plan_version,
                event="execution_started",
                message=f"Execution started for plan v{task.plan_version}.",
                timestamp=now,
            )
            session.flush()

            running_task = self._to_task_plan(session, task_row)
            exec_state = self._to_execution_state(session, run_row)
            return running_task, exec_state

    def record_step_started(self, task_id: str, step_number: int) -> None:
        """Persist step transition to RUNNING after verifying it has not already executed."""
        with self._lock, self._db.session_scope() as session:
            run_row = session.scalar(
                select(ExecutionRunModel)
                .where(ExecutionRunModel.task_id == task_id)
                .order_by(ExecutionRunModel.plan_version.desc())
            )
            if run_row is None:
                raise TaskNotFoundError(task_id)

            step_row = session.scalar(
                select(StepExecutionResultModel).where(
                    StepExecutionResultModel.run_id == run_row.run_id,
                    StepExecutionResultModel.step_number == step_number,
                )
            )
            if step_row is None:
                raise ApprovalConflictError(f"Step {step_number} not found in run.")
            if step_row.status != "PENDING":
                raise ApprovalConflictError(
                    f"Duplicate execution of step {step_number} is prohibited."
                )

            now = datetime.now(timezone.utc)
            step_row.status = "RUNNING"
            step_row.started_at = now
            run_row.current_step_number = step_number

            self._record_execution_log(
                session,
                run_id=run_row.run_id,
                task_id=task_id,
                plan_version=run_row.plan_version,
                step_number=step_number,
                event="step_started",
                message=f"Step {step_number} started.",
                timestamp=now,
            )

    def record_step_completed(
        self,
        task_id: str,
        step_number: int,
        *,
        output: dict[str, Any] | None = None,
    ) -> None:
        """Persist step completion, structured output, and artifact metadata if applicable."""
        with self._lock, self._db.session_scope() as session:
            run_row = session.scalar(
                select(ExecutionRunModel)
                .where(ExecutionRunModel.task_id == task_id)
                .order_by(ExecutionRunModel.plan_version.desc())
            )
            if run_row is None:
                raise TaskNotFoundError(task_id)

            step_row = session.scalar(
                select(StepExecutionResultModel).where(
                    StepExecutionResultModel.run_id == run_row.run_id,
                    StepExecutionResultModel.step_number == step_number,
                )
            )
            if step_row is None:
                raise ApprovalConflictError(f"Step {step_number} not found in run.")

            now = datetime.now(timezone.utc)
            duration_ms = (
                int((now - step_row.started_at).total_seconds() * 1000)
                if step_row.started_at is not None
                else None
            )
            step_row.status = "COMPLETED"
            step_row.completed_at = now
            step_row.duration_ms = duration_ms
            step_row.output_json = canonicalize_json(output) if output is not None else None

            if output is not None and "requested_url" in output:
                session.add(
                    ArtifactModel(
                        artifact_id=uuid4().hex,
                        task_id=task_id,
                        run_id=run_row.run_id,
                        step_number=step_number,
                        artifact_type="web_analysis",
                        storage_ref=f"sqlite://step_execution_results/{task_id}/v{run_row.plan_version}/step-{step_number}",
                        metadata_json=canonicalize_json(
                            {
                                "requested_url": output.get("requested_url"),
                                "final_url": output.get("final_url"),
                                "http_status": output.get("http_status"),
                                "content_length": output.get("content_length"),
                            }
                        ),
                        created_at=now,
                    )
                )
            elif output is not None and "relative_path" in output and "sha256" in output:
                session.add(
                    ArtifactModel(
                        artifact_id=uuid4().hex,
                        task_id=task_id,
                        run_id=run_row.run_id,
                        step_number=step_number,
                        artifact_type="summary_note",
                        storage_ref=str(output["relative_path"]),
                        metadata_json=canonicalize_json(
                            {
                                "title": output.get("title"),
                                "filename": output.get("filename"),
                                "size_bytes": output.get("size_bytes"),
                                "sha256": output.get("sha256"),
                            }
                        ),
                        created_at=now,
                    )
                )

            self._record_execution_log(
                session,
                run_id=run_row.run_id,
                task_id=task_id,
                plan_version=run_row.plan_version,
                step_number=step_number,
                event="step_completed",
                message=f"Step {step_number} completed.",
                timestamp=now,
            )

    def record_step_failed(
        self,
        task_id: str,
        step_number: int,
        error_message: str,
        *,
        uncertain: bool = False,
    ) -> None:
        """Persist step FAILED or NEEDS_REVIEW on error or timeout."""
        with self._lock, self._db.session_scope() as session:
            run_row = session.scalar(
                select(ExecutionRunModel)
                .where(ExecutionRunModel.task_id == task_id)
                .order_by(ExecutionRunModel.plan_version.desc())
            )
            if run_row is None:
                raise TaskNotFoundError(task_id)

            step_row = session.scalar(
                select(StepExecutionResultModel).where(
                    StepExecutionResultModel.run_id == run_row.run_id,
                    StepExecutionResultModel.step_number == step_number,
                )
            )
            if step_row is None:
                raise ApprovalConflictError(f"Step {step_number} not found in run.")

            now = datetime.now(timezone.utc)
            duration_ms = (
                int((now - step_row.started_at).total_seconds() * 1000)
                if step_row.started_at is not None
                else None
            )
            step_status = "NEEDS_REVIEW" if uncertain else "FAILED"
            step_row.status = step_status
            step_row.completed_at = now
            step_row.duration_ms = duration_ms
            step_row.error = error_message

            self._record_execution_log(
                session,
                run_id=run_row.run_id,
                task_id=task_id,
                plan_version=run_row.plan_version,
                step_number=step_number,
                level="WARNING" if uncertain else "ERROR",
                event="step_needs_review" if uncertain else "step_failed",
                message=error_message,
                timestamp=now,
            )

    def complete_execution(self, task_id: str) -> TaskDetailResponse:
        """Persist RUNNING -> COMPLETED transition once all approved steps succeed."""
        with self._lock, self._db.session_scope() as session:
            task_row = session.get(TaskModel, task_id)
            if task_row is None:
                raise TaskNotFoundError(task_id)
            run_row = session.scalar(
                select(ExecutionRunModel)
                .where(
                    ExecutionRunModel.task_id == task_id,
                    ExecutionRunModel.plan_version == task_row.current_plan_version,
                )
            )
            if run_row is None:
                raise TaskNotFoundError(task_id)

            now = datetime.now(timezone.utc)
            task_row.status = TaskStatus.COMPLETED.value
            task_row.updated_at = now

            run_row.status = TaskStatus.COMPLETED.value
            run_row.current_step_number = None
            run_row.completed_at = now

            self._record_event(
                session,
                task_id=task_id,
                event_type="execution_completed",
                from_status=TaskStatus.RUNNING,
                to_status=TaskStatus.COMPLETED,
                plan_version=task_row.current_plan_version,
                detail=f"Plan v{task_row.current_plan_version} execution completed.",
                timestamp=now,
            )
            self._record_execution_log(
                session,
                run_id=run_row.run_id,
                task_id=task_id,
                plan_version=task_row.current_plan_version,
                event="execution_completed",
                message="All approved steps completed successfully.",
                timestamp=now,
            )
            session.flush()
            return self._build_detail(session, task_row)

    def fail_execution(
        self,
        task_id: str,
        error_message: str,
        *,
        uncertain: bool = False,
    ) -> TaskDetailResponse:
        """Persist RUNNING -> FAILED or NEEDS_REVIEW transition."""
        with self._lock, self._db.session_scope() as session:
            task_row = session.get(TaskModel, task_id)
            if task_row is None:
                raise TaskNotFoundError(task_id)
            run_row = session.scalar(
                select(ExecutionRunModel)
                .where(
                    ExecutionRunModel.task_id == task_id,
                    ExecutionRunModel.plan_version == task_row.current_plan_version,
                )
            )
            if run_row is None:
                raise TaskNotFoundError(task_id)

            now = datetime.now(timezone.utc)
            target_status = TaskStatus.NEEDS_REVIEW if uncertain else TaskStatus.FAILED
            task_row.status = target_status.value
            task_row.updated_at = now

            run_row.status = target_status.value
            run_row.current_step_number = None
            run_row.completed_at = now
            run_row.error = error_message

            self._record_event(
                session,
                task_id=task_id,
                event_type="execution_needs_review" if uncertain else "execution_failed",
                from_status=TaskStatus.RUNNING,
                to_status=target_status,
                plan_version=task_row.current_plan_version,
                detail=error_message,
                timestamp=now,
            )
            self._record_execution_log(
                session,
                run_id=run_row.run_id,
                task_id=task_id,
                plan_version=task_row.current_plan_version,
                level="WARNING" if uncertain else "ERROR",
                event="execution_needs_review" if uncertain else "execution_failed",
                message=error_message,
                timestamp=now,
            )
            session.flush()
            return self._build_detail(session, task_row)

    def recover_interrupted_tasks(self) -> int:
        """Safely mark any RUNNING tasks left by a crash/restart as NEEDS_REVIEW."""
        with self._lock, self._db.session_scope() as session:
            running_tasks = session.scalars(
                select(TaskModel).where(TaskModel.status == TaskStatus.RUNNING.value)
            ).all()
            if not running_tasks:
                return 0

            now = datetime.now(timezone.utc)
            recovery_msg = (
                "Backend restarted while task was RUNNING; marked NEEDS_REVIEW "
                "without retrying interrupted tools."
            )
            recovered_count = 0

            for task_row in running_tasks:
                task_row.status = TaskStatus.NEEDS_REVIEW.value
                task_row.approval_status = ApprovalStatus.INVALIDATED.value
                task_row.updated_at = now

                approvals = session.scalars(
                    select(ApprovalModel).where(
                        ApprovalModel.task_id == task_row.task_id,
                        ApprovalModel.is_active.is_(True),
                    )
                ).all()
                for app_row in approvals:
                    app_row.is_active = False
                    if app_row.decision == ApprovalStatus.APPROVED.value:
                        app_row.decision = ApprovalStatus.INVALIDATED.value

                running_runs = session.scalars(
                    select(ExecutionRunModel).where(
                        ExecutionRunModel.task_id == task_row.task_id,
                        ExecutionRunModel.status == TaskStatus.RUNNING.value,
                    )
                ).all()
                for run_row in running_runs:
                    run_row.status = TaskStatus.NEEDS_REVIEW.value
                    run_row.current_step_number = None
                    run_row.completed_at = now
                    run_row.error = recovery_msg

                    step_rows = session.scalars(
                        select(StepExecutionResultModel).where(
                            StepExecutionResultModel.run_id == run_row.run_id
                        )
                    ).all()
                    for sr in step_rows:
                        if sr.status == "RUNNING":
                            sr.status = "NEEDS_REVIEW"
                            sr.completed_at = now
                            sr.error = "Step interrupted by backend restart; outcome uncertain."

                    self._record_execution_log(
                        session,
                        run_id=run_row.run_id,
                        task_id=task_row.task_id,
                        plan_version=run_row.plan_version,
                        level="WARNING",
                        event="execution_interrupted",
                        message=recovery_msg,
                        timestamp=now,
                    )

                self._record_event(
                    session,
                    task_id=task_row.task_id,
                    event_type="execution_interrupted_recovery",
                    from_status=TaskStatus.RUNNING,
                    to_status=TaskStatus.NEEDS_REVIEW,
                    plan_version=task_row.current_plan_version,
                    detail=recovery_msg,
                    timestamp=now,
                )
                recovered_count += 1

            logger.warning(
                "Recovered interrupted RUNNING tasks on startup",
                extra={"recovered_count": recovered_count},
            )
            return recovered_count

    def get_execution(self, task_id: str) -> TaskExecutionState:
        """Return persisted execution state or initial PENDING step preview."""
        with self._lock, self._db.session_scope() as session:
            task_row = session.get(TaskModel, task_id)
            if task_row is None:
                raise TaskNotFoundError(task_id)

            run_row = session.scalar(
                select(ExecutionRunModel)
                .where(ExecutionRunModel.task_id == task_id)
                .order_by(ExecutionRunModel.plan_version.desc())
            )
            if run_row is not None:
                return self._to_execution_state(session, run_row)

            task = self._to_task_plan(session, task_row)
            return TaskExecutionState(
                task_id=task.task_id,
                plan_version=task.plan_version,
                plan_hash=task.plan_hash,
                status=task.status,
                current_step_number=None,
                total_steps=len(task.steps),
                step_results=[
                    StepExecutionResult(
                        step_number=step.step_number,
                        title=step.title,
                        tool_name=step.tool_name,
                        arguments=copy.deepcopy(step.arguments),
                        status="PENDING",
                    )
                    for step in task.steps
                ],
            )

    def get_step_results(self, task_id: str) -> StepResultsResponse:
        """Return step-level execution results for a task."""
        exec_state = self.get_execution(task_id)
        return StepResultsResponse(
            task_id=exec_state.task_id,
            plan_version=exec_state.plan_version,
            status=exec_state.status,
            steps=exec_state.step_results,
        )

    def get_execution_logs(self, task_id: str) -> ExecutionLogsResponse:
        """Return persisted chronological execution logs for a task."""
        with self._lock, self._db.session_scope() as session:
            if session.get(TaskModel, task_id) is None:
                raise TaskNotFoundError(task_id)
            rows = session.scalars(
                select(ExecutionLogModel)
                .where(ExecutionLogModel.task_id == task_id)
                .order_by(ExecutionLogModel.timestamp.asc())
            ).all()
            logs = [
                ExecutionLogEntry(
                    log_id=entry.log_id,
                    task_id=entry.task_id,
                    plan_version=entry.plan_version,
                    step_number=entry.step_number,
                    level=entry.level,  # type: ignore[arg-type]
                    event=entry.event,
                    message=entry.message,
                    timestamp=entry.timestamp,
                )
                for entry in rows
            ]
            return ExecutionLogsResponse(task_id=task_id, logs=logs)
