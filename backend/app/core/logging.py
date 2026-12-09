"""Structured JSON logging with automatic secret redaction."""

import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any

_SENSITIVE_KEY_PARTS = (
    "secret",
    "token",
    "password",
    "passwd",
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "cookie",
    "private_key",
    "database_url",
)
_SENSITIVE_VALUE_RE = re.compile(
    r"(?i)(bearer\s+[a-z0-9\-._~+/]+=*|(?:api[_-]?key|token|secret|password|cookie)\s*[:=]\s*\S+)"
)


def _redact_string(text: str) -> str:
    """Mask inline credential patterns inside log strings."""
    return _SENSITIVE_VALUE_RE.sub("[REDACTED]", text)


def _redact_value(value: Any) -> Any:
    """Recursively mask sensitive values inside dicts, lists, and strings."""
    if isinstance(value, dict):
        return _redact_mapping(value)
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    if isinstance(value, tuple):
        return [_redact_value(item) for item in value]
    if isinstance(value, str):
        return _redact_string(value)
    return value


def _redact_mapping(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively mask sensitive keys in structured log extras."""
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        if any(part in key.lower() for part in _SENSITIVE_KEY_PARTS):
            cleaned[key] = "[REDACTED]"
        else:
            cleaned[key] = _redact_value(value)
    return cleaned


class StructuredJsonFormatter(logging.Formatter):
    """Emit single-line JSON log records without leaking sensitive fields."""

    _RESERVED_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys()) | {
        "message",
        "asctime",
    }

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": _redact_string(record.getMessage()),
        }

        extras = {
            key: value
            for key, value in record.__dict__.items()
            if key not in self._RESERVED_ATTRS and not key.startswith("_")
        }
        if extras:
            payload["context"] = _redact_mapping(extras)

        if record.exc_info:
            payload["exception"] = _redact_string(self.formatException(record.exc_info))

        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging handler with structured JSON output."""
    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(StructuredJsonFormatter())

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))


def get_logger(name: str) -> logging.Logger:
    """Return a named application logger."""
    return logging.getLogger(name)
