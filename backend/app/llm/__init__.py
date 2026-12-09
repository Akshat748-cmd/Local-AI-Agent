"""Local Ollama LLM client package."""

from app.llm.ollama_client import (
    OllamaChatResult,
    OllamaClient,
    OllamaError,
    OllamaInvalidResponseError,
    OllamaModelNotFoundError,
    OllamaStatusResult,
    OllamaTimeoutError,
    OllamaUnavailableError,
)

__all__ = [
    "OllamaChatResult",
    "OllamaClient",
    "OllamaError",
    "OllamaInvalidResponseError",
    "OllamaModelNotFoundError",
    "OllamaStatusResult",
    "OllamaTimeoutError",
    "OllamaUnavailableError",
]
