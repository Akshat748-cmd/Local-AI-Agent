"""Phase 5 tests for SQLite persistence, restart durability, recovery, and backups."""

from datetime import datetime, timezone
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.config.settings import Settings
from app.core.task_manager import TaskManager
from app.database.engine import DatabaseManager, restore_database
from app.database.models import (
    ApprovalModel,
    ArtifactModel,
    MessageModel,
    PlanStepModel,
    TaskModel,
)
from app.llm import OllamaClient
from app.main import create_app
from app.schemas.tasks import TaskStatus
from app.tools.web_fetch import WebPageFetcher


def _build_persistent_app(
    db_path: Path,
    *,
    two_step_plan: bool = False,
):
    steps = [
        {
            "step_number": 1,
            "title": "Fetch primary page",
            "description": "Fetch https://example.com",
            "tool_name": "web.fetch_page",
            "arguments": {"url": "https://example.com"},
            "risk_level": "medium",
        }
    ]
    if two_step_plan:
        steps.append(
            {
                "step_number": 2,
                "title": "Fetch secondary page",
                "description": "Fetch https://example.org",
                "tool_name": "web.fetch_page",
                "arguments": {"url": "https://example.org"},
                "risk_level": "medium",
            }
        )

    plan_json = {
        "objective": "Analyze public website",
        "steps": steps,
        "required_tools": [
            {
                "tool_name": "web.fetch_page",
                "purpose": "Fetch HTML",
                "risk_level": "medium",
                "required_arguments": {"url": "https://example.com"},
            }
        ],
        "missing_information": [],
        "clarification_questions": [],
        "risk_classification": "medium",
    }

    def ollama_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            if "format" not in body:
                return httpx.Response(
                    200,
                    json={
                        "model": "qwen3:1.7b",
                        "message": {"role": "assistant", "content": "Persisted chat reply."},
                        "done": True,
                        "total_duration": 150_000_000,
                    },
                )
            return httpx.Response(
                200,
                json={
                    "model": "qwen3:1.7b",
                    "message": {"role": "assistant", "content": json.dumps(plan_json)},
                    "done": True,
                },
            )
        return httpx.Response(200, json={"models": [{"name": "qwen3:1.7b"}]})

    def web_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            text="<html><title>Example Persisted</title><body><p>Body text</p></body></html>",
        )

    settings = Settings(
        app_env="test",
        database_path=str(db_path),
        ollama_model="qwen3:1.7b",
    )
    ollama = OllamaClient(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        transport=httpx.MockTransport(ollama_handler),
    )
    fetcher = WebPageFetcher(
        dns_resolver=lambda host, port: ["93.184.216.34"],
        transport=httpx.MockTransport(web_handler),
    )
    return create_app(settings=settings, ollama_client=ollama, web_fetcher=fetcher)


def test_task_approval_execution_activity_and_chat_survive_restart(tmp_path: Path) -> None:
    """Tasks, approvals, execution outputs, logs, artifacts, and chat history persist across restarts."""
    db_path = tmp_path / "agent.db"

    # Session 1: Create chat, plan task, approve, and execute
    app1 = _build_persistent_app(db_path)
    with TestClient(app1) as client1:
        chat_resp = client1.post(
            "/api/chat",
            json={"message": "Hello persistent memory", "conversation_id": "conv-persist"},
        )
        assert chat_resp.status_code == 200

        created = client1.post(
            "/api/tasks/plan",
            json={"instruction": "Analyze https://example.com"},
        )
        assert created.status_code == 201
        plan = created.json()["plan"]
        task_id = plan["task_id"]

        approved = client1.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": 1, "plan_hash": plan["plan_hash"], "comment": "Approved v1"},
        )
        assert approved.status_code == 200

    # Restart 1: Verify approval survives restart BEFORE execution
    app2 = _build_persistent_app(db_path)
    with TestClient(app2) as client2:
        detail2 = client2.get(f"/api/tasks/{task_id}")
        assert detail2.status_code == 200
        assert detail2.json()["plan"]["status"] == "APPROVED"
        assert detail2.json()["plan"]["approval_status"] == "APPROVED"
        assert detail2.json()["execution_eligible"] is True

        executed = client2.post(
            f"/api/tasks/{task_id}/execute",
            json={"plan_version": 1, "plan_hash": plan["plan_hash"]},
        )
        assert executed.status_code == 200
        assert executed.json()["plan"]["status"] == "COMPLETED"

    # Restart 2: Verify execution results, logs, activity, artifacts, and chat survive restart
    app3 = _build_persistent_app(db_path)
    with TestClient(app3) as client3:
        tasks_list = client3.get("/api/tasks").json()["tasks"]
        assert len(tasks_list) == 1
        assert tasks_list[0]["status"] == "COMPLETED"

        exec_resp = client3.get(f"/api/tasks/{task_id}/execution")
        assert exec_resp.status_code == 200
        assert exec_resp.json()["step_results"][0]["output"]["page_title"] == "Example Persisted"

        logs_resp = client3.get(f"/api/tasks/{task_id}/logs")
        assert logs_resp.status_code == 200
        assert len(logs_resp.json()["logs"]) >= 4

        activity = client3.get("/api/activity").json()["events"]
        assert any(ev["event_type"] == "execution_completed" for ev in activity)

        convs = client3.get("/api/conversations").json()["conversations"]
        assert len(convs) == 1
        assert convs[0]["conversation_id"] == "conv-persist"
        assert convs[0]["message_count"] == 2

        msgs = client3.get("/api/conversations/conv-persist/messages").json()["messages"]
        assert [m["role"] for m in msgs] == ["user", "assistant"]
        assert msgs[0]["content"] == "Hello persistent memory"
        assert msgs[1]["content"] == "Persisted chat reply."

        with app3.state.db.session_scope() as session:
            artifacts = session.scalars(select(ArtifactModel)).all()
            assert len(artifacts) == 1
            assert artifacts[0].artifact_type == "web_analysis"


def test_sqlite_wal_foreign_keys_and_transaction_rollback(tmp_path: Path) -> None:
    """SQLite enforces WAL mode, foreign keys, unique constraints, and clean rollback."""
    db_path = tmp_path / "constraints.db"
    db = DatabaseManager(db_path)
    try:
        with db.session_scope() as session:
            fk = session.execute(text("PRAGMA foreign_keys")).scalar()
            mode = session.execute(text("PRAGMA journal_mode")).scalar()
            assert fk == 1
            assert str(mode).lower() == "wal"

        # Foreign key rejection: orphan message without parent conversation
        with pytest.raises(IntegrityError):
            with db.session_scope() as session:
                session.add(
                    MessageModel(
                        message_id="orphan-1",
                        conversation_id="missing-conv",
                        role="user",
                        content="Should fail",
                        created_at=datetime.now(timezone.utc),
                    )
                )

        # Transaction rollback: error inside scope rolls back earlier write
        with pytest.raises(RuntimeError):
            with db.session_scope() as session:
                session.add(
                    TaskModel(
                        task_id="rollback-task",
                        current_plan_version=1,
                        current_plan_hash="abc",
                        user_instruction="Test",
                        objective="Test",
                        risk_classification="low",
                        status="DRAFT",
                        approval_status="PENDING",
                        created_at=datetime.now(timezone.utc),
                        updated_at=datetime.now(timezone.utc),
                    )
                )
                raise RuntimeError("Simulated mid-transaction failure")

        with db.session_scope() as session:
            assert session.get(TaskModel, "rollback-task") is None
    finally:
        db.dispose()


def test_stale_plan_hash_and_duplicate_approval_protection_in_db(tmp_path: Path) -> None:
    """Modified persisted step arguments invalidate hash and reject execution."""
    db_path = tmp_path / "tamper.db"
    app = _build_persistent_app(db_path)

    with TestClient(app) as client:
        created = client.post("/api/tasks/plan", json={"instruction": "Analyze https://example.com"})
        plan = created.json()["plan"]
        task_id = plan["task_id"]

        ok = client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": 1, "plan_hash": plan["plan_hash"]},
        )
        assert ok.status_code == 200

        # Duplicate approval blocked both by manager and unique constraint
        dup = client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": 1, "plan_hash": plan["plan_hash"]},
        )
        assert dup.status_code == 409

        # Simulate out-of-band tampering with persisted step arguments in SQLite
        with app.state.db.session_scope() as session:
            step_row = session.scalar(
                select(PlanStepModel).where(PlanStepModel.task_id == task_id)
            )
            assert step_row is not None
            step_row.arguments_json = json.dumps({"url": "https://tampered.example"})

        # Execution must reject stale/tampered plan hash
        blocked = client.post(
            f"/api/tasks/{task_id}/execute",
            json={"plan_version": 1, "plan_hash": plan["plan_hash"]},
        )
        assert blocked.status_code == 403


def test_interrupted_running_task_recovers_as_needs_review_on_restart(tmp_path: Path) -> None:
    """Backend restart while RUNNING marks task NEEDS_REVIEW and preserves completed steps."""
    db_path = tmp_path / "recovery.db"

    # Session 1: Create 2-step plan, approve, begin execution, complete step 1, leave step 2 RUNNING
    app1 = _build_persistent_app(db_path, two_step_plan=True)
    with TestClient(app1) as client1:
        created = client1.post("/api/tasks/plan", json={"instruction": "Analyze two sites"})
        plan = created.json()["plan"]
        task_id = plan["task_id"]

        client1.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": 1, "plan_hash": plan["plan_hash"]},
        )
        manager1: TaskManager = app1.state.task_manager
        manager1.begin_execution(task_id, plan_version=1, plan_hash=plan["plan_hash"])
        manager1.record_step_started(task_id, 1)
        manager1.record_step_completed(
            task_id,
            1,
            output={"requested_url": "https://example.com", "http_status": 200},
        )
        manager1.record_step_started(task_id, 2)
        # Simulated crash/restart occurs here while step 2 and task are RUNNING!

    # Session 2: Startup lifespan runs recover_interrupted_tasks()
    app2 = _build_persistent_app(db_path, two_step_plan=True)
    with TestClient(app2) as client2:
        detail = client2.get(f"/api/tasks/{task_id}").json()
        assert detail["plan"]["status"] == TaskStatus.NEEDS_REVIEW.value
        assert detail["plan"]["approval_status"] == "INVALIDATED"
        assert detail["execution_eligible"] is False

        exec_state = detail["execution"]
        assert exec_state["status"] == TaskStatus.NEEDS_REVIEW.value
        # Completed step 1 preserved intact; interrupted step 2 marked NEEDS_REVIEW
        assert exec_state["step_results"][0]["status"] == "COMPLETED"
        assert exec_state["step_results"][0]["output"]["http_status"] == 200
        assert exec_state["step_results"][1]["status"] == "NEEDS_REVIEW"

        # Cannot blindly re-execute without explicit review/replanning
        retry_resp = client2.post(f"/api/tasks/{task_id}/execute")
        assert retry_resp.status_code == 409

        # Recovery event and warning log recorded
        event_types = [ev["event_type"] for ev in detail["events"]]
        assert "execution_interrupted_recovery" in event_types
        logs = client2.get(f"/api/tasks/{task_id}/logs").json()["logs"]
        assert any(log["event"] == "execution_interrupted" for log in logs)


def test_sqlite_hot_backup_and_restoration(tmp_path: Path) -> None:
    """Hot WAL backup captures point-in-time state and restores cleanly."""
    active_db = tmp_path / "active.db"
    backup_file = tmp_path / "backups" / "agent-backup.db"
    restored_db = tmp_path / "restored.db"

    app = _build_persistent_app(active_db)
    with TestClient(app) as client:
        t1 = client.post("/api/tasks/plan", json={"instruction": "Task one"}).json()["plan"]
        app.state.db.backup_to(backup_file)
        assert backup_file.exists()

        # Mutate active DB after backup
        client.post("/api/tasks/plan", json={"instruction": "Task two"})
        assert len(client.get("/api/tasks").json()["tasks"]) == 2

    # Restore backup into restored_db and verify only Task one exists
    restore_database(backup_file, restored_db)
    app_restored = _build_persistent_app(restored_db)
    with TestClient(app_restored) as restored_client:
        tasks = restored_client.get("/api/tasks").json()["tasks"]
        assert len(tasks) == 1
        assert tasks[0]["task_id"] == t1["task_id"]
