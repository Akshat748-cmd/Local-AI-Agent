"""TDD tests verifying real SQLite dashboard queries, dynamic health checks, and zero demo seeding."""

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.llm import OllamaClient
from app.main import create_app


def _make_app(
    tmp_path: Path,
    *,
    model: str = "llama3.2:3b",
    ollama_handler=None,
    create_workspace: bool = True,
):
    ws_root = tmp_path / "workspace"
    if create_workspace:
        ws_root.mkdir(parents=True, exist_ok=True)
        (ws_root / "notes.txt").write_text("User real note\n", encoding="utf-8")

    db_path = tmp_path / "real_agent.db"
    settings = Settings(
        app_env="test",
        database_path=str(db_path),
        workspace_root=str(ws_root),
        ollama_model=model,
    )

    def default_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": model}]})
        if req.url.path == "/api/chat":
            plan_payload = {
                "objective": "List real workspace root",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "List root",
                        "description": "List workspace files",
                        "tool_name": "workspace.list_dir",
                        "arguments": {"path": "."},
                        "risk_level": "low",
                    }
                ],
                "required_tools": [
                    {
                        "tool_name": "workspace.list_dir",
                        "purpose": "List workspace files",
                        "risk_level": "low",
                        "required_arguments": {"path": "."},
                    }
                ],
                "missing_information": [],
                "clarification_questions": [],
                "risk_classification": "low",
            }
            return httpx.Response(
                200,
                json={
                    "model": model,
                    "message": {"role": "assistant", "content": json.dumps(plan_payload)},
                    "done": True,
                },
            )
        return httpx.Response(404)

    ollama = OllamaClient(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        transport=httpx.MockTransport(ollama_handler or default_handler),
    )
    return create_app(settings=settings, ollama_client=ollama), ws_root, db_path


def test_empty_database_dashboard_summary_has_zero_counts_and_no_seeding(
    tmp_path: Path,
) -> None:
    app, ws_root, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        assert not (ws_root / "data" / "demo").exists()

        summary = client.get("/api/dashboard/summary")
        assert summary.status_code == 200
        body = summary.json()
        assert body["total_tasks"] == 0
        assert body["completed_tasks"] == 0
        assert body["pending_approvals"] == 0
        assert body["recent_activity"] == []

        tasks_res = client.get("/api/tasks")
        assert tasks_res.status_code == 200
        assert tasks_res.json()["tasks"] == []

        convs_res = client.get("/api/conversations")
        assert convs_res.status_code == 200
        assert convs_res.json()["conversations"] == []


def test_dashboard_summary_updates_from_real_sqlite_lifecycle_and_restart(
    tmp_path: Path,
) -> None:
    app, _, db_path = _make_app(tmp_path)
    with TestClient(app) as client:
        plan_res = client.post("/api/tasks/plan", json={"instruction": "List workspace"})
        assert plan_res.status_code == 201
        plan = plan_res.json()["plan"]
        task_id = plan["task_id"]

        after_plan = client.get("/api/dashboard/summary").json()
        assert after_plan["total_tasks"] == 1
        assert after_plan["completed_tasks"] == 0
        assert after_plan["pending_approvals"] == 1
        assert len(after_plan["recent_activity"]) >= 3
        assert after_plan["recent_activity"][0]["task_id"] == task_id

        app_res = client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": plan["plan_version"], "plan_hash": plan["plan_hash"]},
        )
        assert app_res.status_code == 200

        after_approve = client.get("/api/dashboard/summary").json()
        assert after_approve["pending_approvals"] == 0

        exec_res = client.post(
            f"/api/tasks/{task_id}/execute",
            json={"plan_version": plan["plan_version"], "plan_hash": plan["plan_hash"]},
        )
        assert exec_res.status_code == 200
        assert exec_res.json()["execution"]["status"] == "COMPLETED"

        after_exec = client.get("/api/dashboard/summary").json()
        assert after_exec["total_tasks"] == 1
        assert after_exec["completed_tasks"] == 1
        assert after_exec["pending_approvals"] == 0

    # Recreate fresh FastAPI instance pointing at same SQLite file to verify persistence
    settings2 = Settings(
        app_env="test",
        database_path=str(db_path),
        workspace_root=str(tmp_path / "workspace"),
        ollama_model="llama3.2:3b",
    )
    app2 = create_app(settings=settings2)
    with TestClient(app2) as client2:
        reloaded = client2.get("/api/dashboard/summary").json()
        assert reloaded["total_tasks"] == 1
        assert reloaded["completed_tasks"] == 1
        assert reloaded["pending_approvals"] == 0
        assert any(ev["to_status"] == "COMPLETED" for ev in reloaded["recent_activity"])


def test_system_status_distinguishes_dynamic_model_error_and_unavailable_states(
    tmp_path: Path,
) -> None:
    # 1. Dynamic custom model verified in /api/system/status & /api/chat/status
    app_ok, _, _ = _make_app(tmp_path / "ok", model="custom-local:7b")
    with TestClient(app_ok) as client:
        sys_body = client.get("/api/system/status").json()
        assert sys_body["ollama"]["model"] == "custom-local:7b"
        assert sys_body["ollama"]["status"] == "ready"
        chat_body = client.get("/api/chat/status").json()
        assert chat_body["model"] == "custom-local:7b"
        assert chat_body["status"] == "ready"

    # 2. Ollama HTTP 500 error -> distinct status="error"
    app_err, _, _ = _make_app(
        tmp_path / "err",
        ollama_handler=lambda req: httpx.Response(500, json={"error": "internal crash"}),
    )
    with TestClient(app_err) as client:
        sys_body = client.get("/api/system/status").json()
        assert sys_body["ollama"]["reachable"] is False
        assert sys_body["ollama"]["status"] == "error"

    # 3. Missing workspace directory -> workspace.status="unavailable"
    app_ws_missing, _, _ = _make_app(tmp_path / "no_ws", create_workspace=False)
    with TestClient(app_ws_missing) as client:
        sys_body = client.get("/api/system/status").json()
        assert sys_body["workspace"]["status"] == "unavailable"


def test_sqlite_unavailable_reported_as_error_in_system_status(tmp_path: Path) -> None:
    app, _, _ = _make_app(tmp_path / "db_err")

    class BrokenSessionContext:
        def __enter__(self):
            raise RuntimeError("Simulated SQLite read failure")

        def __exit__(self, *_args):
            return False

    with TestClient(app) as client:
        app.state.db.session_scope = lambda: BrokenSessionContext()  # type: ignore[method-assign]
        body = client.get("/api/system/status").json()
        assert body["database"]["status"] == "error"


def test_real_file_listing_reflects_actual_workspace_only(tmp_path: Path) -> None:
    app, _, _ = _make_app(tmp_path / "files")
    with TestClient(app) as client:
        res = client.get("/api/workspace/list", params={"path": "."})
        assert res.status_code == 200
        names = [e["name"] for e in res.json()["entries"]]
        assert "notes.txt" in names
        assert "demo" not in names
