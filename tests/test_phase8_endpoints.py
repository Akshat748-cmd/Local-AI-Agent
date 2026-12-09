"""Phase 8 integration tests for /api/system/status and read-only /api/workspace endpoints."""

from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.llm import OllamaClient
from app.main import create_app


def _build_phase8_app(tmp_path: Path, *, ollama_reachable: bool = True, model_present: bool = True):
    ws_root = tmp_path / "workspace"
    ws_root.mkdir(parents=True, exist_ok=True)
    demo_dir = ws_root / "data" / "demo"
    demo_dir.mkdir(parents=True, exist_ok=True)
    (demo_dir / "sample_report.txt").write_text(
        "Synthetic Quarterly Demo Report\nStatus: OK\n",
        encoding="utf-8",
    )
    (ws_root / ".env").write_text("API_KEY=do_not_read\n", encoding="utf-8")

    db_path = tmp_path / "agent.db"
    settings = Settings(
        app_env="test",
        database_path=str(db_path),
        workspace_root=str(ws_root),
        ollama_model="qwen3:1.7b",
    )

    def handler(req: httpx.Request) -> httpx.Response:
        if not ollama_reachable:
            raise httpx.ConnectError("Connection refused", request=req)
        if req.url.path == "/api/tags":
            models = [{"name": "qwen3:1.7b"}] if model_present else [{"name": "other:latest"}]
            return httpx.Response(200, json={"models": models})
        return httpx.Response(200, json={"done": True})

    ollama = OllamaClient(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        transport=httpx.MockTransport(handler),
    )
    return create_app(settings=settings, ollama_client=ollama)


def test_system_status_reports_live_components_when_ready(tmp_path: Path) -> None:
    app = _build_phase8_app(tmp_path, ollama_reachable=True, model_present=True)
    with TestClient(app) as client:
        res = client.get("/api/system/status")
        assert res.status_code == 200
        body = res.json()
        assert body["backend"]["status"] == "ok"
        assert body["backend"]["host"] == "127.0.0.1"
        assert body["backend"]["port"] == 8000
        assert body["ollama"]["reachable"] is True
        assert body["ollama"]["model_available"] is True
        assert body["ollama"]["status"] == "ready"
        assert body["database"]["status"] == "ok"
        assert body["database"]["wal_mode"] is True
        assert body["database"]["foreign_keys"] is True
        assert body["workspace"]["status"] == "ok"


def test_system_status_reports_ollama_unavailable_and_model_missing(tmp_path: Path) -> None:
    app_offline = _build_phase8_app(tmp_path / "offline", ollama_reachable=False)
    with TestClient(app_offline) as client:
        res = client.get("/api/system/status")
        assert res.status_code == 200
        body = res.json()
        assert body["backend"]["status"] == "ok"
        assert body["database"]["status"] == "ok"
        assert body["ollama"]["reachable"] is False
        assert body["ollama"]["status"] == "unavailable"

    app_missing = _build_phase8_app(tmp_path / "missing", ollama_reachable=True, model_present=False)
    with TestClient(app_missing) as client:
        res = client.get("/api/system/status")
        assert res.status_code == 200
        body = res.json()
        assert body["ollama"]["reachable"] is True
        assert body["ollama"]["model_available"] is False
        assert body["ollama"]["status"] == "model_missing"


def test_workspace_browser_endpoints_allow_scoped_reads_and_block_secrets_and_traversal(
    tmp_path: Path,
) -> None:
    app = _build_phase8_app(tmp_path)
    with TestClient(app) as client:
        list_res = client.get("/api/workspace/list", params={"path": "data/demo"})
        assert list_res.status_code == 200
        list_body = list_res.json()
        names = [entry["name"] for entry in list_body["entries"]]
        assert "sample_report.txt" in names

        read_res = client.get("/api/workspace/read", params={"path": "data/demo/sample_report.txt"})
        assert read_res.status_code == 200
        read_body = read_res.json()
        assert "Synthetic Quarterly Demo Report" in read_body["content"]

        blocked_env = client.get("/api/workspace/read", params={"path": ".env"})
        assert blocked_env.status_code == 403

        blocked_traversal = client.get("/api/workspace/read", params={"path": "../secret.txt"})
        assert blocked_traversal.status_code == 403

        blocked_list_traversal = client.get("/api/workspace/list", params={"path": "../../"})
        assert blocked_list_traversal.status_code == 403
