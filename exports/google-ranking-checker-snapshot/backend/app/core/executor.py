"""Controlled sequential execution engine for approved registered tools."""

import asyncio
from pathlib import Path

from pydantic import ValidationError

from app.core.logging import get_logger
from app.core.task_manager import TaskManager
from app.schemas.tasks import TaskDetailResponse
from app.tools.notes_tools import NotesSaveSummaryArgs, NotesToolError, NotesTools
from app.tools.registry import get_registered_tool
from app.tools.web_fetch import WebFetchArgs, WebFetchError, WebPageFetcher
from app.tools.workspace_tools import (
    WorkspaceListDirArgs,
    WorkspaceReadFileArgs,
    WorkspaceToolError,
    WorkspaceTools,
)

logger = get_logger(__name__)


class ToolExecutor:
    """Executes approved task plans sequentially using strictly registered tools."""

    def __init__(
        self,
        task_manager: TaskManager,
        web_fetcher: WebPageFetcher,
        workspace_tools: WorkspaceTools | None = None,
        notes_tools: NotesTools | None = None,
    ) -> None:
        self._task_manager = task_manager
        self._web_fetcher = web_fetcher
        self._workspace_tools = workspace_tools or WorkspaceTools(Path.cwd())
        self._notes_tools = notes_tools or NotesTools(Path.cwd())

    async def execute_task(
        self,
        task_id: str,
        *,
        plan_version: int | None = None,
        plan_hash: str | None = None,
        step_arguments: list[dict] | None = None,
    ) -> TaskDetailResponse:
        """Verify backend approval binding and execute approved steps sequentially."""
        plan, _ = self._task_manager.begin_execution(
            task_id,
            plan_version=plan_version,
            plan_hash=plan_hash,
            step_arguments=step_arguments,
        )

        for step in plan.steps:
            self._task_manager.record_step_started(task_id, step.step_number)

            if step.tool_name is None:
                self._task_manager.record_step_completed(
                    task_id,
                    step.step_number,
                    output={"note": "Reasoning step completed without external tool action."},
                )
                continue

            registered = get_registered_tool(step.tool_name)
            if registered is None or not registered.executable:
                err_msg = (
                    f"Tool '{step.tool_name}' is not enabled for execution in this phase."
                )
                self._task_manager.record_step_failed(task_id, step.step_number, err_msg)
                return self._task_manager.fail_execution(task_id, err_msg)

            try:
                if step.tool_name == "web.fetch_page":
                    args = WebFetchArgs.model_validate(step.arguments)
                    result = await self._web_fetcher.fetch(args)
                    output_payload = result.model_dump(mode="json")
                elif step.tool_name == "workspace.list_dir":
                    args = WorkspaceListDirArgs.model_validate(step.arguments)
                    result = self._workspace_tools.list_dir(args)
                    output_payload = result.model_dump(mode="json")
                elif step.tool_name == "workspace.read_file":
                    args = WorkspaceReadFileArgs.model_validate(step.arguments)
                    result = self._workspace_tools.read_file(args)
                    output_payload = result.model_dump(mode="json")
                elif step.tool_name == "notes.save_summary":
                    args = NotesSaveSummaryArgs.model_validate(step.arguments)
                    result = self._notes_tools.save_summary(args)
                    output_payload = result.model_dump(mode="json")
                else:
                    err_msg = f"Unsupported executable tool '{step.tool_name}'."
                    self._task_manager.record_step_failed(task_id, step.step_number, err_msg)
                    return self._task_manager.fail_execution(task_id, err_msg)

            except ValidationError as exc:
                err_msg = f"Invalid arguments for {step.tool_name}: {exc.errors()[0]['msg']}"
                self._task_manager.record_step_failed(task_id, step.step_number, err_msg)
                return self._task_manager.fail_execution(task_id, err_msg)
            except WebFetchError as exc:
                self._task_manager.record_step_failed(
                    task_id,
                    step.step_number,
                    exc.message,
                    uncertain=exc.uncertain,
                )
                return self._task_manager.fail_execution(
                    task_id,
                    exc.message,
                    uncertain=exc.uncertain,
                )
            except (WorkspaceToolError, NotesToolError) as exc:
                self._task_manager.record_step_failed(
                    task_id,
                    step.step_number,
                    exc.message,
                )
                return self._task_manager.fail_execution(task_id, exc.message)
            except asyncio.CancelledError:
                msg = "Execution was interrupted; marked NEEDS_REVIEW instead of retrying."
                self._task_manager.record_step_failed(
                    task_id, step.step_number, msg, uncertain=True
                )
                self._task_manager.fail_execution(task_id, msg, uncertain=True)
                raise
            except Exception as exc:
                logger.exception(
                    "Unexpected tool failure",
                    extra={"task_id": task_id, "step_number": step.step_number},
                )
                msg = (
                    f"Unexpected error during {step.tool_name} ({type(exc).__name__}); "
                    "marked NEEDS_REVIEW."
                )
                self._task_manager.record_step_failed(
                    task_id, step.step_number, msg, uncertain=True
                )
                return self._task_manager.fail_execution(task_id, msg, uncertain=True)

            self._task_manager.record_step_completed(
                task_id,
                step.step_number,
                output=output_payload,
            )

        return self._task_manager.complete_execution(task_id)
