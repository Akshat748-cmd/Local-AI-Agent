"""Asynchronous HTTP client for the local Ollama API."""

from dataclasses import dataclass
import time
from typing import Any

import httpx

from app.core.logging import get_logger

logger = get_logger(__name__)


class OllamaError(Exception):
    """Base error raised by the local Ollama client."""

    def __init__(self, message: str, *, status_code: int, error_code: str) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code


class OllamaUnavailableError(OllamaError):
    """Raised when the local Ollama server cannot be reached."""

    def __init__(self, message: str = "Local Ollama service is unavailable.") -> None:
        super().__init__(message, status_code=503, error_code="ollama_unavailable")


class OllamaTimeoutError(OllamaError):
    """Raised when Ollama exceeds connection or response timeouts."""

    def __init__(self, message: str = "Local Ollama request timed out.") -> None:
        super().__init__(message, status_code=504, error_code="ollama_timeout")


class OllamaModelNotFoundError(OllamaError):
    """Raised when the configured model is not available in Ollama."""

    def __init__(self, model: str) -> None:
        super().__init__(
            f"Configured Ollama model '{model}' was not found locally.",
            status_code=404,
            error_code="model_not_found",
        )


class OllamaInvalidResponseError(OllamaError):
    """Raised when Ollama returns malformed JSON or an invalid payload."""

    def __init__(self, message: str = "Ollama returned an invalid response.") -> None:
        super().__init__(message, status_code=502, error_code="invalid_ollama_response")


@dataclass(frozen=True)
class OllamaChatResult:
    """Normalized plain-text completion returned by Ollama."""

    content: str
    model: str
    duration_ms: int


@dataclass(frozen=True)
class OllamaStatusResult:
    """Availability status of the local Ollama daemon and configured model."""

    reachable: bool
    model: str
    model_available: bool
    status: str
    detail: str


class OllamaClient:
    """Async client communicating strictly with the local Ollama HTTP API."""

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        connect_timeout_seconds: float = 5.0,
        response_timeout_seconds: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._connect_timeout = connect_timeout_seconds
        self._response_timeout = response_timeout_seconds
        self._transport = transport

    @property
    def model(self) -> str:
        """Return configured model name."""
        return self._model

    def _build_client(self, *, response_timeout: float | None = None) -> httpx.AsyncClient:
        timeout = httpx.Timeout(
            timeout=response_timeout or self._response_timeout,
            connect=self._connect_timeout,
        )
        return httpx.AsyncClient(
            base_url=self._base_url,
            timeout=timeout,
            transport=self._transport,
        )

    async def chat(self, prompt: str) -> OllamaChatResult:
        """Send a single-turn user message to Ollama /api/chat without tools."""
        return await self.chat_messages([{"role": "user", "content": prompt}])

    async def chat_messages(
        self,
        messages: list[dict[str, str]],
        *,
        response_format: str | dict[str, Any] | None = None,
        think: bool | None = None,
    ) -> OllamaChatResult:
        """Send structured messages to Ollama /api/chat without tool execution."""
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "stream": False,
        }
        if response_format is not None:
            payload["format"] = response_format
        if think is not None:
            payload["think"] = think

        started = time.perf_counter()
        try:
            async with self._build_client() as client:
                response = await client.post("/api/chat", json=payload)
        except httpx.TimeoutException as exc:
            logger.warning("Ollama chat request timed out", extra={"model": self._model})
            raise OllamaTimeoutError() from exc
        except httpx.RequestError as exc:
            logger.warning("Ollama service unreachable", extra={"model": self._model})
            raise OllamaUnavailableError() from exc

        elapsed_ms = int((time.perf_counter() - started) * 1000)

        if response.status_code == 404:
            raise OllamaModelNotFoundError(self._model)

        data = self._parse_json(response)

        if response.status_code >= 400:
            err_text = str(data.get("error", "")) if isinstance(data, dict) else ""
            if "not found" in err_text.lower():
                raise OllamaModelNotFoundError(self._model)
            raise OllamaInvalidResponseError(
                f"Ollama returned HTTP {response.status_code}."
            )

        if not isinstance(data, dict):
            raise OllamaInvalidResponseError()

        message_obj = data.get("message")
        if not isinstance(message_obj, dict):
            raise OllamaInvalidResponseError("Missing assistant message object.")

        content = message_obj.get("content")
        if not isinstance(content, str) or not content.strip():
            raise OllamaInvalidResponseError("Assistant response content was empty.")

        # Explicitly treat output as plain text; never execute or forward tool_calls.
        model_name = data.get("model")
        resolved_model = (
            model_name if isinstance(model_name, str) and model_name.strip() else self._model
        )

        total_duration_ns = data.get("total_duration")
        if isinstance(total_duration_ns, int) and total_duration_ns > 0:
            duration_ms = max(1, total_duration_ns // 1_000_000)
        else:
            duration_ms = max(0, elapsed_ms)

        logger.info(
            "Ollama chat completed",
            extra={"model": resolved_model, "duration_ms": duration_ms},
        )
        return OllamaChatResult(
            content=content,
            model=resolved_model,
            duration_ms=duration_ms,
        )

    async def check_status(self) -> OllamaStatusResult:
        """Check whether local Ollama is reachable and has the configured model."""
        try:
            async with self._build_client(response_timeout=self._connect_timeout) as client:
                response = await client.get("/api/tags")
        except httpx.RequestError:
            return OllamaStatusResult(
                reachable=False,
                model=self._model,
                model_available=False,
                status="unavailable",
                detail="Ollama local API is not reachable on 127.0.0.1.",
            )

        if response.status_code >= 400:
            return OllamaStatusResult(
                reachable=False,
                model=self._model,
                model_available=False,
                status="error",
                detail=f"Ollama returned HTTP {response.status_code}.",
            )

        try:
            data = response.json()
        except ValueError:
            return OllamaStatusResult(
                reachable=False,
                model=self._model,
                model_available=False,
                status="error",
                detail="Ollama /api/tags returned invalid JSON.",
            )

        models_raw = data.get("models") if isinstance(data, dict) else None
        installed_names: set[str] = set()
        if isinstance(models_raw, list):
            for entry in models_raw:
                if isinstance(entry, dict):
                    name = entry.get("name") or entry.get("model")
                    if isinstance(name, str) and name.strip():
                        installed_names.add(name.strip())

        model_available = self._model in installed_names or (
            f"{self._model}:latest" in installed_names
        )
        if model_available:
            return OllamaStatusResult(
                reachable=True,
                model=self._model,
                model_available=True,
                status="ready",
                detail=f"Connected to local Ollama ({self._model}).",
            )

        return OllamaStatusResult(
            reachable=True,
            model=self._model,
            model_available=False,
            status="model_missing",
            detail=f"Ollama is running, but model '{self._model}' is not installed.",
        )

    @staticmethod
    def _parse_json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise OllamaInvalidResponseError("Ollama returned non-JSON payload.") from exc
