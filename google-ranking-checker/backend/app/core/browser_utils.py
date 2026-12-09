"""Shared local browser executable discovery and retrieval outcome types."""

from collections.abc import Callable
from dataclasses import dataclass, field
import os
from pathlib import Path

from app.schemas.ranking import RankCheckResponse, ScreenshotEvidence


class BrowserNotAvailableError(RuntimeError):
    """Raised when the configured local browser executable or Playwright runtime cannot start."""


ChromeNotAvailableError = BrowserNotAvailableError

BROWSER_DISPLAY_NAMES: dict[str, str] = {
    "edge": "Microsoft Edge",
    "chrome": "Google Chrome",
}


class RunCancelledError(Exception):
    """Internal exception raised when user cancels an active automatic check."""


@dataclass
class AutoRetrievalOutcome:
    """Structured result emitted by local browser SERP retrievers."""

    state: str  # "completed" | "blocked" | "cancelled" | "error"
    pages_scanned: int
    blocked_reason: str | None
    error_detail: str | None
    screenshots: list[ScreenshotEvidence]
    result: RankCheckResponse | None
    search_engine: str = "Microsoft Bing"
    matched_title: str | None = None
    search_url: str | None = None
    market_params: dict[str, str] = field(default_factory=dict)
    location_notice: str | None = None


def find_installed_edge_path() -> Path | None:
    """Locate local Windows Microsoft Edge binary (msedge.exe) if present."""
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Microsoft/Edge/Application/msedge.exe",
    ]
    for candidate in candidates:
        if str(candidate) and candidate.is_file():
            return candidate
    return None


def find_installed_chrome_path() -> Path | None:
    """Locate local Windows Google Chrome binary (chrome.exe) if present."""
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Google/Chrome/Application/chrome.exe",
    ]
    for candidate in candidates:
        if str(candidate) and candidate.is_file():
            return candidate
    return None


def resolve_browser_executable(
    browser: str = "edge",
    *,
    edge_finder: Callable[[], Path | None] = find_installed_edge_path,
    chrome_finder: Callable[[], Path | None] = find_installed_chrome_path,
) -> tuple[Path, str]:
    """Resolve installed executable and display name without silent cross-browser fallback."""
    selected = browser.strip().lower()
    if selected not in BROWSER_DISPLAY_NAMES:
        raise BrowserNotAvailableError(
            f"Unsupported browser '{browser}'. Expected 'edge' or 'chrome'."
        )

    display_name = BROWSER_DISPLAY_NAMES[selected]
    if selected == "edge":
        edge_path = edge_finder()
        if edge_path is None:
            raise BrowserNotAvailableError(
                "Installed Microsoft Edge (msedge.exe) was not found. Automatic retrieval halted without switching browsers."
            )
        return edge_path, display_name

    chrome_path = chrome_finder()
    if chrome_path is None:
        raise BrowserNotAvailableError(
            "Installed Google Chrome (chrome.exe) was not found. Automatic retrieval halted without switching browsers."
        )
    return chrome_path, display_name
