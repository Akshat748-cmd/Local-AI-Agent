"""Safe local filesystem storage for Google SERP screenshot evidence and run JSON."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from uuid import uuid4

SAFE_ID_RE = re.compile(r"^[a-z0-9-]+$")
SAFE_PNG_NAME_RE = re.compile(r"^[a-z0-9_-]+\.png$")


class EvidencePathError(ValueError):
    """Raised on unsafe or non-existent screenshot/report paths."""


class EvidenceStore:
    """Stores captured screenshots and run metadata cleanly inside reports_root."""

    def __init__(self, reports_root: Path) -> None:
        self.reports_root = reports_root.resolve()
        self._run_dirs: dict[str, Path] = {}

    def create_run_dir(self) -> tuple[str, str, Path]:
        """Create and register a safe date/run_id folder under data/ranking-reports."""
        now = datetime.now(timezone.utc)
        date_str = now.strftime("%Y-%m-%d")
        run_id = f"run-{now.strftime('%H%M%S')}-{uuid4().hex[:8]}"
        if not SAFE_ID_RE.match(run_id):
            raise EvidencePathError("Generated run_id failed safety validation.")

        run_dir = (self.reports_root / date_str / run_id).resolve()
        if not run_dir.is_relative_to(self.reports_root):
            raise EvidencePathError("Resolved report directory escapes reports root.")

        run_dir.mkdir(parents=True, exist_ok=True)
        self._run_dirs[run_id] = run_dir
        return date_str, run_id, run_dir

    def get_run_dir(self, run_id: str) -> Path | None:
        """Resolve an existing run directory safely from memory or on-disk date dirs."""
        if not SAFE_ID_RE.match(run_id):
            return None

        cached = self._run_dirs.get(run_id)
        if cached is not None and cached.is_dir() and cached.is_relative_to(self.reports_root):
            return cached

        if not self.reports_root.is_dir():
            return None

        for date_dir in self.reports_root.iterdir():
            if not date_dir.is_dir():
                continue
            candidate = (date_dir / run_id).resolve()
            if candidate.is_dir() and candidate.is_relative_to(self.reports_root):
                self._run_dirs[run_id] = candidate
                return candidate
        return None

    def build_screenshot_path(self, run_id: str, filename: str) -> Path:
        """Return a traversal-safe PNG path inside the run directory."""
        if not SAFE_PNG_NAME_RE.match(filename):
            raise EvidencePathError(f"Invalid screenshot filename '{filename}'.")
        run_dir = self.get_run_dir(run_id)
        if run_dir is None:
            raise EvidencePathError(f"Unknown run_id '{run_id}'.")
        target = (run_dir / filename).resolve()
        if not target.is_relative_to(run_dir) or target.parent != run_dir:
            raise EvidencePathError("Screenshot path escapes run directory.")
        return target

    def resolve_existing_screenshot(self, run_id: str, filename: str) -> Path | None:
        """Look up an existing PNG file cleanly without allowing traversal."""
        try:
            candidate = self.build_screenshot_path(run_id, filename)
        except EvidencePathError:
            return None
        return candidate if candidate.is_file() else None

    def write_result_json(self, run_id: str, payload: dict[str, object]) -> Path:
        """Persist non-sensitive run summary metadata to result.json."""
        run_dir = self.get_run_dir(run_id)
        if run_dir is None:
            raise EvidencePathError(f"Unknown run_id '{run_id}'.")
        target = (run_dir / "result.json").resolve()
        if not target.is_relative_to(run_dir) or target.parent != run_dir:
            raise EvidencePathError("Result JSON path escapes run directory.")
        target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return target
