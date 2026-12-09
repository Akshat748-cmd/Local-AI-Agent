"""Backend Phase 1 unit and API tests."""

import json
import logging

from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.core.logging import StructuredJsonFormatter
from app.main import create_app


def test_health_endpoint_returns_ok() -> None:
    """GET /api/health returns typed status payload."""
    app = create_app(Settings(app_env="test"))
    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["app_name"] == "Local AI Agent"
    assert payload["version"] == "0.1.0"
    assert payload["environment"] == "test"
    assert "timestamp" in payload


def test_settings_bind_loopback_and_parse_cors() -> None:
    """Default host binds to 127.0.0.1 and comma-separated CORS origins parse cleanly."""
    default_settings = Settings()
    assert default_settings.backend_host == "127.0.0.1"
    assert default_settings.backend_port == 8000
    assert "http://127.0.0.1:3000" in default_settings.cors_origins

    custom = Settings(cors_origins="http://127.0.0.1:3000, http://localhost:3000")
    assert custom.cors_origins == ["http://127.0.0.1:3000", "http://localhost:3000"]


def test_cors_restricts_disallowed_origin() -> None:
    """CORS allows local Next.js origin and omits header for external origins."""
    app = create_app(Settings(app_env="test"))
    with TestClient(app) as client:
        allowed = client.get(
            "/api/health",
            headers={"Origin": "http://127.0.0.1:3000"},
        )
        blocked = client.get(
            "/api/health",
            headers={"Origin": "https://example.com"},
        )

    assert allowed.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"
    assert "access-control-allow-origin" not in blocked.headers


def test_structured_logging_redacts_secrets() -> None:
    """Structured JSON log formatter masks sensitive keys and inline tokens."""
    formatter = StructuredJsonFormatter()
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Attempted call with Bearer abc123secrettoken",
        args=(),
        exc_info=None,
    )
    record.api_key = "super-secret-value"

    parsed = json.loads(formatter.format(record))
    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "app.test"
    assert "[REDACTED]" in parsed["message"]
    assert "abc123secrettoken" not in parsed["message"]
    assert parsed["context"]["api_key"] == "[REDACTED]"
