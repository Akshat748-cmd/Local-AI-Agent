"""Phase 6 tests for workspace.list_dir, workspace.read_file, notes.save_summary, and security."""

import json
import os
from pathlib import Path
import subprocess

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config.settings import Settings
from app.database.models import ArtifactModel
from app.llm import OllamaClient
from app.main import create_app
from app.tools import workspace_tools as ws_mod
from app.tools.notes_tools import NotesTools
from app.tools.web_fetch import WebPageFetcher
from app.tools.workspace_tools import WorkspaceSecurityError, WorkspaceTools, resolve_safe_workspace_path


def _build_ws_app(
    ws_root: Path,
    db_path: Path,
    plan_payload: dict,
    *,
    max_list_entries: int = 200,
    max_read_bytes: int = 131072,
    max_note_bytes: int = 65536,
    web_handler=None,
):
    settings = Settings(
        app_env="test",
        database_path=str(db_path),
        workspace_root=str(ws_root),
        workspace_list_max_entries=max_list_entries,
        workspace_read_max_bytes=max_read_bytes,
        notes_subdir="data/notes",
        notes_max_bytes=max_note_bytes,
        ollama_model="qwen3:1.7b",
    )
    ollama = OllamaClient(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={
                    "model": "qwen3:1.7b",
                    "message": {"role": "assistant", "content": json.dumps(plan_payload)},
                    "done": True,
                },
            )
        ),
    )
    fetcher = WebPageFetcher(
        dns_resolver=lambda host, port: ["93.184.216.34"],
        transport=httpx.MockTransport(
            web_handler
            or (
                lambda req: httpx.Response(
                    200,
                    headers={"Content-Type": "text/html"},
                    text="<html><title>Still Works</title><body><p>OK</p></body></html>",
                )
            )
        ),
    )
    return create_app(
        settings=settings,
        ollama_client=ollama,
        web_fetcher=fetcher,
        workspace_tools=WorkspaceTools(
            ws_root,
            max_list_entries=max_list_entries,
            max_read_bytes=max_read_bytes,
        ),
        notes_tools=NotesTools(
            ws_root,
            notes_subdir="data/notes",
            max_note_bytes=max_note_bytes,
        ),
    )


def _plan_and_execute(client: TestClient, instruction: str, *, approve: bool = True):
    created = client.post("/api/tasks/plan", json={"instruction": instruction})
    assert created.status_code == 201
    plan = created.json()["plan"]
    task_id = plan["task_id"]
    if approve:
        app_resp = client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": plan["plan_version"], "plan_hash": plan["plan_hash"]},
        )
        assert app_resp.status_code == 200
    exec_resp = client.post(
        f"/api/tasks/{task_id}/execute",
        json={"plan_version": plan["plan_version"], "plan_hash": plan["plan_hash"]},
    )
    return plan, exec_resp


def test_workspace_root_and_nested_listing_and_read_file(tmp_path: Path) -> None:
    """workspace.list_dir lists root & nested dirs; workspace.read_file reads allowed text files."""
    ws = tmp_path / "ws"
    (ws / "docs" / "nested").mkdir(parents=True)
    (ws / "README.md").write_text("# Root Readme\nLine 2\n", encoding="utf-8")
    (ws / "docs" / "nested" / "notes.txt").write_text("Nested text content", encoding="utf-8")
    db_path = tmp_path / "agent.db"

    plan_payload = {
        "objective": "List workspace and read nested note",
        "steps": [
            {
                "step_number": 1,
                "title": "List workspace root",
                "description": "List root entries",
                "tool_name": "workspace.list_dir",
                "arguments": {"path": "."},
                "risk_level": "low",
            },
            {
                "step_number": 2,
                "title": "List nested docs",
                "description": "List docs/nested",
                "tool_name": "workspace.list_dir",
                "arguments": {"path": "docs/nested"},
                "risk_level": "low",
            },
            {
                "step_number": 3,
                "title": "Read nested file",
                "description": "Read docs/nested/notes.txt",
                "tool_name": "workspace.read_file",
                "arguments": {"path": "docs/nested/notes.txt"},
                "risk_level": "low",
            },
        ],
        "required_tools": [],
        "missing_information": [],
        "clarification_questions": [],
        "risk_classification": "low",
    }

    app = _build_ws_app(ws, db_path, plan_payload)
    with TestClient(app) as client:
        _, exec_resp = _plan_and_execute(client, "Inspect workspace")
        assert exec_resp.status_code == 200
        data = exec_resp.json()
        assert data["plan"]["status"] == "COMPLETED"

        step1 = data["execution"]["step_results"][0]["output"]
        names1 = {e["name"] for e in step1["entries"]}
        assert "README.md" in names1
        assert "docs" in names1

        step2 = data["execution"]["step_results"][1]["output"]
        assert step2["resolved_relative_path"] == "docs/nested"
        assert step2["entries"][0]["name"] == "notes.txt"

        step3 = data["execution"]["step_results"][2]["output"]
        assert step3["relative_path"] == "docs/nested/notes.txt"
        assert step3["content"] == "Nested text content"
        assert step3["operation_mode"] == "read_only"


@pytest.mark.parametrize(
    "bad_path",
    [
        "../outside.txt",
        "docs/../../outside.txt",
        "C:\\Windows\\System32\\drivers\\etc\\hosts",
        "D:/secret.txt",
        "/etc/passwd",
        "\\\\server\\share\\file.txt",
        "file:///C:/Windows/win.ini",
        "~/.ssh/id_rsa",
    ],
)
def test_path_traversal_and_absolute_path_rejected(tmp_path: Path, bad_path: str) -> None:
    """Path traversal, drive letters, UNC paths, and absolute paths are blocked."""
    ws = tmp_path / "ws"
    ws.mkdir()
    with pytest.raises(WorkspaceSecurityError):
        resolve_safe_workspace_path(ws, bad_path)


def test_symlink_and_junction_escape_rejected(tmp_path: Path) -> None:
    """Symbolic links or Windows junctions pointing outside workspace are rejected."""
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("TOP SECRET", encoding="utf-8")

    escape_dir = ws / "escape_link"
    created_link = False
    try:
        os.symlink(outside, escape_dir, target_is_directory=True)
        created_link = True
    except OSError:
        # On Windows without Developer Mode, directory junctions work without admin rights.
        if os.name == "nt":
            res = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(escape_dir), str(outside)],
                capture_output=True,
                text=True,
            )
            created_link = res.returncode == 0

    if created_link:
        with pytest.raises(WorkspaceSecurityError):
            resolve_safe_workspace_path(ws, "escape_link/secret.txt")

        # list_dir on root must not expose escaping symlink/junction target contents
        tools = WorkspaceTools(ws)
        listed = tools.list_dir(ws_mod.WorkspaceListDirArgs(path="."))
        assert all(e.name != "escape_link" for e in listed.entries)
    else:
        # Fallback deterministic verification of symlink detection hook
        fake_link = ws / "docs"
        fake_link.mkdir()
        (fake_link / "item.txt").write_text("hi", encoding="utf-8")
        orig = ws_mod._is_reparse_or_symlink
        try:
            ws_mod._is_reparse_or_symlink = lambda p: p.name == "docs"
            orig_resolve = Path.resolve

            def fake_resolve(self: Path, strict: bool = False) -> Path:
                if self.name == "docs":
                    return outside
                return orig_resolve(self, strict=strict)

            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(Path, "resolve", fake_resolve)
                with pytest.raises(WorkspaceSecurityError):
                    resolve_safe_workspace_path(ws, "docs/item.txt")
        finally:
            ws_mod._is_reparse_or_symlink = orig


def test_file_size_limit_disallowed_formats_and_secret_files_rejected(tmp_path: Path) -> None:
    """Rejects oversized files, disallowed/binary extensions, and .env/credential files."""
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / ".env").write_text("API_KEY=secret123", encoding="utf-8")
    (ws / ".env.local").write_text("TOKEN=abc", encoding="utf-8")
    (ws / "credentials.json").write_text('{"key": "123"}', encoding="utf-8")
    (ws / "secrets.txt").write_text("hidden", encoding="utf-8")
    (ws / "private.pem").write_text("KEY", encoding="utf-8")
    (ws / "run.ps1").write_text("Write-Host 'hi'", encoding="utf-8")
    (ws / "tool.exe").write_bytes(b"MZ\x00\x01")
    (ws / "fake.txt").write_bytes(b"hello\x00binary")
    (ws / "large.txt").write_text("a" * 2048, encoding="utf-8")
    (ws / "ok.md").write_text("Allowed markdown", encoding="utf-8")

    tools = WorkspaceTools(ws, max_read_bytes=1024)

    assert tools.read_file(ws_mod.WorkspaceReadFileArgs(path="ok.md")).content == "Allowed markdown"

    for sensitive in (".env", ".env.local", "credentials.json", "secrets.txt", "private.pem", "run.ps1", "tool.exe", "fake.txt"):
        with pytest.raises(ws_mod.WorkspaceToolError):
            tools.read_file(ws_mod.WorkspaceReadFileArgs(path=sensitive))

    with pytest.raises(ws_mod.WorkspaceValidationError, match="exceeds maximum read limit"):
        tools.read_file(ws_mod.WorkspaceReadFileArgs(path="large.txt"))


def test_notes_save_summary_requires_approval_blocks_duplicates_and_persists(tmp_path: Path) -> None:
    """notes.save_summary requires approval, blocks overwrite duplicates, and survives restart."""
    ws = tmp_path / "ws"
    ws.mkdir()
    db_path = tmp_path / "agent.db"

    note_plan = {
        "objective": "Save project summary note",
        "steps": [
            {
                "step_number": 1,
                "title": "Save summary note",
                "description": "Write summary to data/notes",
                "tool_name": "notes.save_summary",
                "arguments": {
                    "title": "Phase 6 Summary",
                    "body": "Workspace tools verified cleanly.",
                    "filename": "phase6-summary",
                },
                "risk_level": "medium",
            }
        ],
        "required_tools": [],
        "missing_information": [],
        "clarification_questions": [],
        "risk_classification": "medium",
    }

    app1 = _build_ws_app(ws, db_path, note_plan)
    with TestClient(app1) as client1:
        # 1. Unapproved execution blocked; file must NOT exist
        plan_unapproved, unapproved_resp = _plan_and_execute(
            client1, "Save summary", approve=False
        )
        assert unapproved_resp.status_code == 403
        assert not (ws / "data" / "notes" / "phase6-summary.md").exists()

        # 2. Approve and execute -> note created & artifact persisted
        approved_resp = client1.post(
            f"/api/tasks/{plan_unapproved['task_id']}/approve",
            json={"plan_version": 1, "plan_hash": plan_unapproved["plan_hash"]},
        )
        assert approved_resp.status_code == 200
        exec_ok = client1.post(
            f"/api/tasks/{plan_unapproved['task_id']}/execute",
            json={"plan_version": 1, "plan_hash": plan_unapproved["plan_hash"]},
        )
        assert exec_ok.status_code == 200
        assert exec_ok.json()["plan"]["status"] == "COMPLETED"
        out = exec_ok.json()["execution"]["step_results"][0]["output"]
        assert out["relative_path"] == "data/notes/phase6-summary.md"
        assert out["operation_mode"] == "write"
        saved_file = ws / "data" / "notes" / "phase6-summary.md"
        assert saved_file.exists()
        assert "Workspace tools verified cleanly." in saved_file.read_text(encoding="utf-8")

        # 3. Duplicate note protection: second task targeting same filename fails without overwriting
        _, dup_exec = _plan_and_execute(client1, "Save duplicate summary", approve=True)
        assert dup_exec.status_code == 200
        assert dup_exec.json()["plan"]["status"] == "FAILED"
        assert "already exists" in dup_exec.json()["execution"]["error"].lower()

    # 4. Restart persistence check: note task, logs, and summary_note artifact survive restart
    app2 = _build_ws_app(ws, db_path, note_plan)
    with TestClient(app2) as client2:
        detail = client2.get(f"/api/tasks/{plan_unapproved['task_id']}").json()
        assert detail["plan"]["status"] == "COMPLETED"
        assert detail["execution"]["step_results"][0]["output"]["sha256"] == out["sha256"]

        with app2.state.db.session_scope() as session:
            artifacts = session.scalars(select(ArtifactModel)).all()
            assert len(artifacts) == 1
            assert artifacts[0].artifact_type == "summary_note"
            assert artifacts[0].storage_ref == "data/notes/phase6-summary.md"


def test_disabled_tools_remain_blocked_and_web_fetch_still_works(tmp_path: Path) -> None:
    """Disabled tools (workspace.write_file, system.run_command) fail; web.fetch_page works."""
    ws = tmp_path / "ws"
    ws.mkdir()
    db_path = tmp_path / "agent.db"

    disabled_plan = {
        "objective": "Attempt disabled command",
        "steps": [
            {
                "step_number": 1,
                "title": "Run shell command",
                "description": "Attempt disabled tool",
                "tool_name": "system.run_command",
                "arguments": {"command": "echo hi"},
                "risk_level": "high",
            }
        ],
        "required_tools": [],
        "missing_information": [],
        "clarification_questions": [],
        "risk_classification": "high",
    }

    app_disabled = _build_ws_app(ws, db_path, disabled_plan)
    with TestClient(app_disabled) as client:
        catalog = client.get("/api/tools").json()["tools"]
        by_name = {t["name"]: t for t in catalog}
        assert by_name["web.fetch_page"]["executable"] is True
        assert by_name["workspace.list_dir"]["executable"] is True
        assert by_name["workspace.read_file"]["executable"] is True
        assert by_name["notes.save_summary"]["executable"] is True
        assert by_name["workspace.write_file"]["executable"] is False
        assert by_name["system.run_command"]["executable"] is False

        _, exec_resp = _plan_and_execute(client, "Run command", approve=True)
        assert exec_resp.json()["plan"]["status"] == "FAILED"
        assert "not enabled" in exec_resp.json()["execution"]["error"].lower()

    web_plan = {
        "objective": "Fetch public page",
        "steps": [
            {
                "step_number": 1,
                "title": "Fetch example.com",
                "description": "Fetch public page",
                "tool_name": "web.fetch_page",
                "arguments": {"url": "https://example.com"},
                "risk_level": "medium",
            }
        ],
        "required_tools": [],
        "missing_information": [],
        "clarification_questions": [],
        "risk_classification": "medium",
    }
    app_web = _build_ws_app(ws, tmp_path / "web.db", web_plan)
    with TestClient(app_web) as client_web:
        _, web_exec = _plan_and_execute(client_web, "Fetch example.com", approve=True)
        assert web_exec.json()["plan"]["status"] == "COMPLETED"
        assert web_exec.json()["execution"]["step_results"][0]["output"]["page_title"] == "Still Works"
