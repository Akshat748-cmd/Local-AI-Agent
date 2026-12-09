"""Backend Phase 2 tests for Ollama client and POST /api/chat using mocked HTTP."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config.settings import Settings
from app.llm import OllamaClient
from app.main import create_app
from app.schemas.chat import ChatResponse


def _build_test_client(
    handler,
    *,
    max_message_length: int = 4000,
    max_request_body_bytes: int = 32768,
) -> TestClient:
    settings = Settings(
        app_env="test",
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="qwen3:1.7b",
        chat_max_message_length=max_message_length,
        max_request_body_bytes=max_request_body_bytes,
    )
    transport = httpx.MockTransport(handler)
    client = OllamaClient(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        transport=transport,
    )
    app = create_app(settings=settings, ollama_client=client)
    return TestClient(app)


def test_chat_success_with_mocked_ollama() -> None:
    """POST /api/chat returns validated ChatResponse from mocked Ollama /api/chat."""
    captured_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        body = json.loads(request.content.decode("utf-8"))
        captured_payloads.append(body)
        return httpx.Response(
            200,
            json={
                "model": "qwen3:1.7b",
                "message": {"role": "assistant", "content": "Hello! I am Qwen3."},
                "done": True,
                "total_duration": 250_000_000,
            },
        )

    with _build_test_client(handler) as client:
        response = client.post("/api/chat", json={"message": "Hi Qwen3"})

    assert response.status_code == 200
    parsed = ChatResponse.model_validate(response.json())
    assert parsed.response == "Hello! I am Qwen3."
    assert parsed.model == "qwen3:1.7b"
    assert parsed.status == "completed"
    assert parsed.duration_ms == 250
    assert len(parsed.conversation_id) > 0

    assert len(captured_payloads) == 1
    assert captured_payloads[0]["stream"] is False
    assert "tools" not in captured_payloads[0]


def test_chat_preserves_conversation_id_when_provided() -> None:
    """POST /api/chat echoes valid caller-supplied conversation_id."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "qwen3:1.7b",
                "message": {"role": "assistant", "content": "Follow-up reply."},
                "done": True,
            },
        )

    with _build_test_client(handler) as client:
        response = client.post(
            "/api/chat",
            json={"message": "Continue", "conversation_id": "conv-123_abc"},
        )

    assert response.status_code == 200
    assert response.json()["conversation_id"] == "conv-123_abc"


def test_chat_ollama_connection_failure() -> None:
    """POST /api/chat returns 503 when local Ollama is unreachable."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    with _build_test_client(handler) as client:
        response = client.post("/api/chat", json={"message": "Hello"})

    assert response.status_code == 503
    assert "unavailable" in response.json()["detail"].lower()


def test_chat_ollama_timeout() -> None:
    """POST /api/chat returns 504 when Ollama times out."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Timed out", request=request)

    with _build_test_client(handler) as client:
        response = client.post("/api/chat", json={"message": "Hello"})

    assert response.status_code == 504
    assert "timed out" in response.json()["detail"].lower()


def test_chat_model_not_found() -> None:
    """POST /api/chat returns 404 when Ollama reports the model is missing."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404,
            json={"error": "model 'qwen3:1.7b' not found"},
        )

    with _build_test_client(handler) as client:
        response = client.post("/api/chat", json={"message": "Hello"})

    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


def test_chat_invalid_ollama_response() -> None:
    """POST /api/chat returns 502 when Ollama returns an empty or malformed response."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"model": "qwen3:1.7b", "message": {}})

    with _build_test_client(handler) as client:
        response = client.post("/api/chat", json={"message": "Hello"})

    assert response.status_code == 502


def test_chat_rejects_empty_and_invalid_messages() -> None:
    """Empty, whitespace-only, over-length, and oversized requests are rejected."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Ollama should not be called for invalid input")

    with _build_test_client(handler, max_message_length=20, max_request_body_bytes=1024) as client:
        empty_resp = client.post("/api/chat", json={"message": ""})
        ws_resp = client.post("/api/chat", json={"message": "   \n\t  "})
        bad_conv = client.post(
            "/api/chat",
            json={"message": "hi", "conversation_id": "../bad"},
        )
        long_msg = client.post("/api/chat", json={"message": "a" * 21})
        oversized = client.post("/api/chat", json={"message": "b" * 1500})

    assert empty_resp.status_code == 422
    assert ws_resp.status_code == 422
    assert bad_conv.status_code == 422
    assert long_msg.status_code == 422
    assert oversized.status_code == 413


def test_chat_status_endpoint_reports_model_availability() -> None:
    """GET /api/chat/status reports ready when model exists and model_missing otherwise."""

    def ready_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": [{"name": "qwen3:1.7b"}]})

    def missing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": [{"name": "other:latest"}]})

    with _build_test_client(ready_handler) as client:
        ready = client.get("/api/chat/status")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert ready.json()["model_available"] is True

    with _build_test_client(missing_handler) as client:
        missing = client.get("/api/chat/status")
    assert missing.status_code == 200
    assert missing.json()["status"] == "model_missing"
    assert missing.json()["model_available"] is False


def test_settings_rejects_non_local_ollama_url() -> None:
    """Hosted external URLs are rejected for OLLAMA_BASE_URL."""
    with pytest.raises(ValidationError):
        Settings(ollama_base_url="https://api.openai.com")
