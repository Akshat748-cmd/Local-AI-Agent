"""Pydantic schemas for local Ollama chat API."""

from datetime import datetime
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_CONVERSATION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class ChatRequest(BaseModel):
    """Incoming chat message payload."""

    message: str = Field(..., min_length=1, max_length=32000)
    conversation_id: str | None = Field(default=None, max_length=128)

    @field_validator("message")
    @classmethod
    def validate_non_empty_message(cls, value: str) -> str:
        """Reject empty or whitespace-only prompts."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty.")
        return cleaned

    @field_validator("conversation_id")
    @classmethod
    def validate_conversation_id(cls, value: str | None) -> str | None:
        """Allow optional safe alphanumeric/hyphen/underscore conversation IDs."""
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not _CONVERSATION_ID_RE.match(cleaned):
            raise ValueError(
                "conversation_id may only contain letters, digits, hyphens, and underscores."
            )
        return cleaned


class ChatResponse(BaseModel):
    """Typed response returned by POST /api/chat."""

    conversation_id: str
    response: str
    model: str
    status: Literal["completed"] = "completed"
    duration_ms: int | None = None


class ChatStatusResponse(BaseModel):
    """Local Ollama availability and model status returned by GET /api/chat/status."""

    reachable: bool
    model: str
    model_available: bool
    status: Literal["ready", "model_missing", "unavailable", "error"]
    detail: str


class ConversationMessage(BaseModel):
    """Persisted user or assistant message."""

    model_config = ConfigDict(extra="forbid")

    message_id: str
    conversation_id: str
    role: Literal["user", "assistant"]
    content: str
    model: str | None = None
    duration_ms: int | None = None
    created_at: datetime


class ConversationSummary(BaseModel):
    """Summary of a persisted local chat conversation."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    title: str
    message_count: int
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    """List of persisted conversations."""

    model_config = ConfigDict(extra="forbid")

    conversations: list[ConversationSummary]


class ConversationMessagesResponse(BaseModel):
    """Ordered message transcript for a persisted conversation."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    messages: list[ConversationMessage]
