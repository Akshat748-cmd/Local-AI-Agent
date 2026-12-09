"""Controlled workspace summary note writer (notes.save_summary)."""

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.tools.workspace_tools import (
    WorkspaceSecurityError,
    _ensure_within_workspace,
    resolve_safe_workspace_path,
)

_SLUG_CLEAN_RE = re.compile(r"[^a-z0-9]+")


class NotesToolError(Exception):
    """Base error raised by notes.save_summary."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotesSecurityError(NotesToolError):
    """Raised when note path/filename attempts traversal or escapes notes directory."""


class NotesDuplicateError(NotesToolError):
    """Raised when a target note file already exists (overwrite prohibited)."""


class NotesValidationError(NotesToolError):
    """Raised when note content exceeds allowed size limits or is invalid."""


class NotesSaveSummaryArgs(BaseModel):
    """Strict input contract for notes.save_summary."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=150)
    body: str = Field(..., min_length=1, max_length=65536)
    filename: str | None = Field(default=None, max_length=100)

    @field_validator("title", "body")
    @classmethod
    def validate_non_whitespace(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Note title and body cannot be empty.")
        return cleaned

    @field_validator("filename")
    @classmethod
    def validate_safe_filename_hint(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if (
            "\x00" in cleaned
            or "/" in cleaned
            or "\\" in cleaned
            or ".." in cleaned
            or ":" in cleaned
        ):
            raise ValueError(
                "filename must be a simple name without paths, slashes, or traversal."
            )
        return cleaned


class NotesSaveSummaryResult(BaseModel):
    """Structured output returned by notes.save_summary."""

    model_config = ConfigDict(extra="forbid")

    title: str
    relative_path: str
    filename: str
    size_bytes: int
    sha256: str
    created_at: datetime
    operation_mode: Literal["write"] = "write"


def _slugify(text: str) -> str:
    lowered = text.lower().strip()
    if lowered.endswith(".md"):
        lowered = lowered[:-3]
    slug = _SLUG_CLEAN_RE.sub("-", lowered).strip("-")
    return (slug[:48].strip("-") or "summary")


class NotesTools:
    """Writes validated summary notes into a dedicated workspace subdirectory."""

    def __init__(
        self,
        workspace_root: str | Path,
        *,
        notes_subdir: str = "data/notes",
        max_note_bytes: int = 65536,
    ) -> None:
        self._workspace_root = Path(workspace_root).resolve()
        self._notes_subdir = notes_subdir
        self._max_note_bytes = max_note_bytes

    def _resolve_notes_dir(self) -> Path:
        try:
            notes_dir, _ = resolve_safe_workspace_path(
                self._workspace_root,
                self._notes_subdir,
                allow_empty=False,
            )
        except WorkspaceSecurityError as exc:
            raise NotesSecurityError(exc.message) from exc
        notes_dir.mkdir(parents=True, exist_ok=True)
        return _ensure_within_workspace(self._workspace_root, notes_dir)

    def save_summary(self, args: NotesSaveSummaryArgs) -> NotesSaveSummaryResult:
        """Save a new Markdown summary note exclusively (never overwrites existing files)."""
        notes_dir = self._resolve_notes_dir()
        now = datetime.now(timezone.utc)

        if args.filename is not None:
            safe_slug = _slugify(args.filename)
            filename = f"{safe_slug}.md"
        else:
            safe_slug = _slugify(args.title)
            stamp = now.strftime("%Y%m%d-%H%M%S")
            suffix = uuid4().hex[:6]
            filename = f"{stamp}-{safe_slug}-{suffix}.md"

        target_path = (notes_dir / filename).resolve()
        if not target_path.is_relative_to(notes_dir):
            raise NotesSecurityError(
                "Resolved note path escapes the dedicated notes directory."
            )

        rendered = (
            f"# {args.title}\n\n"
            f"_Created: {now.isoformat()}_\n\n"
            f"{args.body}\n"
        )
        encoded = rendered.encode("utf-8")
        if len(encoded) > self._max_note_bytes:
            raise NotesValidationError(
                f"Note content ({len(encoded)} bytes) exceeds maximum limit of "
                f"{self._max_note_bytes} bytes."
            )

        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            fd = os.open(target_path, flags, 0o600)
        except FileExistsError as exc:
            raise NotesDuplicateError(
                f"Note '{filename}' already exists; overwriting existing notes is prohibited."
            ) from exc
        except OSError as exc:
            raise NotesToolError(f"Failed to write note '{filename}'.") from exc

        try:
            with os.fdopen(fd, "wb", closefd=True) as handle:
                fd = -1
                handle.write(encoded)
        except OSError as exc:
            raise NotesToolError(f"Failed to write note '{filename}'.") from exc
        finally:
            if fd != -1:
                os.close(fd)

        digest = hashlib.sha256(encoded).hexdigest()
        rel_posix = target_path.relative_to(self._workspace_root).as_posix()

        return NotesSaveSummaryResult(
            title=args.title,
            relative_path=rel_posix,
            filename=filename,
            size_bytes=len(encoded),
            sha256=digest,
            created_at=now,
        )
