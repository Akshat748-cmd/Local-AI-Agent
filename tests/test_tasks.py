"""Phase 3 tests for AgentPlanner, TaskManager, and task/approval APIs."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.core.task_manager import TaskManager, UnauthorizedExecutionError
from app.llm import OllamaClient
from app.main import create_app
from app.schemas.tasks import ApprovalStatus, PlanStep, TaskStatus


def _valid_ollama_plan_payload(extra: dict | None = None) -> dict:
    plan_json = {
        "objective": "Inspect workspace files and summarize README.md",
        "steps": [
            {
                "step_number": 1,
                "title": "List workspace directory",
                "description": "List files in the root workspace.",
                "tool_name": "workspace.list_dir",
                "arguments": {"path": "."},
                "risk_level": "low",
            },
            {
                "step_number": 2,
                "title": "Read README",
                "description": "Read README.md contents.",
                "tool_name": "workspace.read_file",
                "arguments": {"path": "README.md"},
                "risk_level": "low",
            },
        ],
        "required_tools": [
            {
                "tool_name": "workspace.list_dir",
                "purpose": "Inspect project root",
                "risk_level": "low",
                "required_arguments": {"path": "."},
            },
            {
                "tool_name": "workspace.read_file",
                "purpose": "Read README.md",
                "risk_level": "low",
                "required_arguments": {"path": "README.md"},
            },
        ],
        "missing_information": [],
        "clarification_questions": [],
        "risk_classification": "low",
    }
    if extra:
        plan_json.update(extra)
    return {
        "model": "qwen3:1.7b",
        "message": {"role": "assistant", "content": json.dumps(plan_json)},
        "done": True,
    }


def _build_client(handler) -> tuple[TestClient, TaskManager]:
    settings = Settings(app_env="test", ollama_model="qwen3:1.7b")
    ollama = OllamaClient(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        transport=httpx.MockTransport(handler),
    )
    manager = TaskManager()
    app = create_app(settings=settings, ollama_client=ollama, task_manager=manager)
    return TestClient(app), manager


def test_valid_plan_generation_requires_pending_approval() -> None:
    """Valid model plan creates AWAITING_APPROVAL task and ignores untrusted approval fields."""

    def handler(request: httpx.Request) -> httpx.Response:
        # Even if model tries to inject status/approved, backend must ignore it.
        return httpx.Response(
            200,
            json=_valid_ollama_plan_payload(
                {"status": "APPROVED", "approved": True, "approval_status": "APPROVED"}
            ),
        )

    client, manager = _build_client(handler)
    with client:
        resp = client.post(
            "/api/tasks/plan",
            json={"instruction": "Inspect workspace files and summarize README.md"},
        )

    assert resp.status_code == 201
    data = resp.json()
    plan = data["plan"]
    assert plan["status"] == TaskStatus.AWAITING_APPROVAL.value
    assert plan["approval_status"] == ApprovalStatus.PENDING.value
    assert plan["plan_version"] == 1
    assert len(plan["steps"]) == 2
    assert len(plan["required_tools"]) == 2
    assert data["execution_eligible"] is False

    # Unauthorized execution must be blocked before approval
    with pytest.raises(UnauthorizedExecutionError):
        manager.assert_execution_authorized(plan["task_id"])


def test_malformed_model_output_and_unregistered_tools_rejected() -> None:
    """Non-JSON, invalid schema, or unregistered tool names return HTTP 502 safely."""

    def non_json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"model": "qwen3:1.7b", "message": {"content": "not valid json"}},
        )

    client1, _ = _build_client(non_json_handler)
    with client1:
        r1 = client1.post("/api/tasks/plan", json={"instruction": "Do something"})
    assert r1.status_code == 502

    def bad_tool_handler(request: httpx.Request) -> httpx.Response:
        bad = _valid_ollama_plan_payload()
        content = json.loads(bad["message"]["content"])
        content["steps"][0]["tool_name"] = "evil.arbitrary_exec"
        bad["message"]["content"] = json.dumps(content)
        return httpx.Response(200, json=bad)

    client2, _ = _build_client(bad_tool_handler)
    with client2:
        r2 = client2.post("/api/tasks/plan", json={"instruction": "Run custom tool"})
    assert r2.status_code == 502
    assert "unregistered tool" in r2.json()["detail"].lower()


def test_risk_escalation_and_needs_review_flow() -> None:
    """High-risk registered tool overrides low model risk; clarification triggers NEEDS_REVIEW."""

    def handler(request: httpx.Request) -> httpx.Response:
        payload = _valid_ollama_plan_payload(
            {
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Write file",
                        "description": "Write output",
                        "tool_name": "workspace.write_file",
                        "arguments": {"path": "out.txt", "content": "hi"},
                        "risk_level": "low",
                    }
                ],
                "required_tools": [],
                "missing_information": ["Target filename not confirmed"],
                "clarification_questions": ["Which file should be updated?"],
                "risk_classification": "low",
            }
        )
        return httpx.Response(200, json=payload)

    client, _ = _build_client(handler)
    with client:
        created = client.post("/api/tasks/plan", json={"instruction": "Write output"})
        assert created.status_code == 201
        plan = created.json()["plan"]
        assert plan["risk_classification"] == "high"
        assert plan["status"] == TaskStatus.NEEDS_REVIEW.value

        # Cannot approve a NEEDS_REVIEW task directly
        approve_resp = client.post(
            f"/api/tasks/{plan['task_id']}/approve",
            json={"plan_version": 1, "plan_hash": plan["plan_hash"]},
        )
        assert approve_resp.status_code == 409


def test_explicit_approval_and_duplicate_approval_protection() -> None:
    """Explicit approval authorizes exact version; duplicate approval returns 409."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_valid_ollama_plan_payload())

    client, manager = _build_client(handler)
    with client:
        created = client.post("/api/tasks/plan", json={"instruction": "Inspect files"})
        plan = created.json()["plan"]
        task_id = plan["task_id"]

        approved = client.post(
            f"/api/tasks/{task_id}/approve",
            json={
                "plan_version": plan["plan_version"],
                "plan_hash": plan["plan_hash"],
                "comment": "Looks safe",
            },
        )
        assert approved.status_code == 200
        assert approved.json()["plan"]["status"] == TaskStatus.APPROVED.value
        assert approved.json()["plan"]["approval_status"] == ApprovalStatus.APPROVED.value
        assert approved.json()["execution_eligible"] is True
        assert manager.assert_execution_authorized(task_id).task_id == task_id

        # Duplicate approval must fail cleanly
        dup = client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": plan["plan_version"], "plan_hash": plan["plan_hash"]},
        )
        assert dup.status_code == 409


def test_rejection_prevents_approval_and_execution() -> None:
    """Rejected plan transitions to REJECTED and blocks subsequent approval/execution."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_valid_ollama_plan_payload())

    client, manager = _build_client(handler)
    with client:
        created = client.post("/api/tasks/plan", json={"instruction": "Inspect files"})
        plan = created.json()["plan"]
        task_id = plan["task_id"]

        rejected = client.post(
            f"/api/tasks/{task_id}/reject",
            json={"plan_version": 1, "reason": "Not needed"},
        )
        assert rejected.status_code == 200
        assert rejected.json()["plan"]["status"] == TaskStatus.REJECTED.value
        assert rejected.json()["plan"]["approval_status"] == ApprovalStatus.REJECTED.value
        assert rejected.json()["execution_eligible"] is False

        approve_after_reject = client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": 1, "plan_hash": plan["plan_hash"]},
        )
        assert approve_after_reject.status_code == 409

    with pytest.raises(UnauthorizedExecutionError):
        manager.assert_execution_authorized(task_id)


def test_cancellation_invalidates_prior_approval_and_blocks_execution() -> None:
    """Cancelling an approved task invalidates approval and prevents execution."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_valid_ollama_plan_payload())

    client, manager = _build_client(handler)
    with client:
        created = client.post("/api/tasks/plan", json={"instruction": "Inspect files"})
        plan = created.json()["plan"]
        task_id = plan["task_id"]

        client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": 1, "plan_hash": plan["plan_hash"]},
        )
        cancelled = client.post(
            f"/api/tasks/{task_id}/cancel",
            json={"reason": "User aborted"},
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["plan"]["status"] == TaskStatus.CANCELLED.value
        assert cancelled.json()["plan"]["approval_status"] == ApprovalStatus.INVALIDATED.value
        assert cancelled.json()["execution_eligible"] is False

        # Cannot approve after cancellation
        reapprove = client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": 1},
        )
        assert reapprove.status_code == 409

    with pytest.raises(UnauthorizedExecutionError):
        manager.assert_execution_authorized(task_id)


def test_stale_version_and_changed_arguments_invalidate_approval() -> None:
    """Modifying step arguments increments plan_version, invalidates approval, and rejects stale approvals."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_valid_ollama_plan_payload())

    client, manager = _build_client(handler)
    with client:
        created = client.post("/api/tasks/plan", json={"instruction": "Inspect files"})
        v1_plan = created.json()["plan"]
        task_id = v1_plan["task_id"]

        # Mismatched step_arguments during approval must be rejected
        bad_args = client.post(
            f"/api/tasks/{task_id}/approve",
            json={
                "plan_version": 1,
                "step_arguments": [{"path": "/etc/passwd"}, {"path": "README.md"}],
            },
        )
        assert bad_args.status_code == 409

        # Approve v1 cleanly
        ok_v1 = client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": 1, "plan_hash": v1_plan["plan_hash"]},
        )
        assert ok_v1.status_code == 200

        # Modify step arguments -> v2, previous approval invalidated
        modified = manager.modify_plan(
            task_id,
            steps=[
                PlanStep(
                    step_number=1,
                    title="List modified directory",
                    description="List backend dir instead",
                    tool_name="workspace.list_dir",
                    arguments={"path": "backend"},
                    risk_level="low",
                )
            ],
            reason="Changed target path",
        )
        assert modified.plan.plan_version == 2
        assert modified.plan.status == TaskStatus.AWAITING_APPROVAL
        assert modified.plan.approval_status == ApprovalStatus.PENDING
        assert modified.execution_eligible is False

        with pytest.raises(UnauthorizedExecutionError):
            manager.assert_execution_authorized(task_id)

        # Stale v1 approval attempt must fail
        stale = client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": 1, "plan_hash": v1_plan["plan_hash"]},
        )
        assert stale.status_code == 409

        # Valid v2 approval succeeds
        ok_v2 = client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": 2, "plan_hash": modified.plan.plan_hash},
        )
        assert ok_v2.status_code == 200
        assert ok_v2.json()["execution_eligible"] is True

        # Activity endpoint reflects full lifecycle
        activity = client.get("/api/activity")
        assert activity.status_code == 200
        event_types = {ev["event_type"] for ev in activity.json()["events"]}
        assert "approval_invalidated" in event_types
        assert "plan_approved" in event_types
