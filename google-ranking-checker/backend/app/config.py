"""Isolated configuration loaded from environment variables and optional local .env file."""

from dataclasses import dataclass
import os
from pathlib import Path

FIXED_LOCATION = "Jaipur, Rajasthan, India"
DEFAULT_CORS_ORIGINS = ("http://127.0.0.1:3001", "http://localhost:3001")
DEFAULT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
DEFAULT_REPORTS_DIR = Path(__file__).resolve().parents[2] / "data" / "ranking-reports"
VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
VALID_BROWSERS = frozenset({"edge", "chrome"})


def _parse_env_file(env_path: Path) -> dict[str, str]:
    """Parse key=value pairs from a .env file using Python standard library only."""
    if not env_path.is_file():
        return {}

    parsed: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        clean_key = key.strip()
        if not clean_key:
            continue
        clean_val = val.strip()
        if len(clean_val) >= 2 and clean_val[0] == clean_val[-1] and clean_val[0] in {'"', "'"}:
            clean_val = clean_val[1:-1]
        parsed[clean_key] = clean_val
    return parsed


def _parse_cors_origins(raw: str | None) -> tuple[str, ...]:
    if not raw or not raw.strip():
        return DEFAULT_CORS_ORIGINS
    items = [item.strip() for item in raw.split(",") if item.strip()]
    return tuple(items) if items else DEFAULT_CORS_ORIGINS


def _parse_port(raw: str | None) -> int:
    value_str = (raw or "8001").strip()
    try:
        port = int(value_str)
    except ValueError as exc:
        raise ValueError(f"Invalid BACKEND_PORT '{value_str}': must be an integer 1-65535.") from exc
    if port < 1 or port > 65535:
        raise ValueError(f"Invalid BACKEND_PORT {port}: must be between 1 and 65535.")
    return port


def _parse_max_body_bytes(raw: str | None) -> int:
    value_str = (raw or "65536").strip()
    try:
        max_bytes = int(value_str)
    except ValueError as exc:
        raise ValueError(
            f"Invalid MAX_REQUEST_BODY_BYTES '{value_str}': must be an integer >= 1024."
        ) from exc
    if max_bytes < 1024:
        raise ValueError(f"Invalid MAX_REQUEST_BODY_BYTES {max_bytes}: must be at least 1024 bytes.")
    return max_bytes


def _parse_log_level(raw: str | None) -> str:
    level = (raw or "INFO").strip().upper()
    if level not in VALID_LOG_LEVELS:
        raise ValueError(
            f"Invalid LOG_LEVEL '{level}': expected one of {', '.join(sorted(VALID_LOG_LEVELS))}."
        )
    return level


def _parse_bounded_int(raw: str | None, *, default: int, minimum: int, maximum: int, name: str) -> int:
    value_str = (raw or str(default)).strip()
    try:
        parsed = int(value_str)
    except ValueError as exc:
        raise ValueError(f"Invalid {name} '{value_str}': must be an integer {minimum}-{maximum}.") from exc
    if parsed < minimum or parsed > maximum:
        raise ValueError(f"Invalid {name} {parsed}: must be between {minimum} and {maximum}.")
    return parsed


def _parse_browser(raw: str | None) -> str:
    browser = (raw or "edge").strip().lower()
    if browser not in VALID_BROWSERS:
        raise ValueError(
            f"Invalid AUTO_BROWSER '{browser}': expected 'edge' or 'chrome'."
        )
    return browser


@dataclass(frozen=True)
class AppConfig:
    """Runtime settings for the isolated Google Ranking Checker FastAPI service."""

    backend_host: str = "127.0.0.1"
    backend_port: int = 8001
    cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    fixed_location: str = FIXED_LOCATION
    max_request_body_bytes: int = 65536
    log_level: str = "INFO"
    auto_browser: str = "edge"
    auto_default_max_pages: int = 3
    auto_hard_max_pages: int = 10
    auto_page_timeout_ms: int = 20000
    auto_run_timeout_seconds: int = 90
    reports_dir: Path = DEFAULT_REPORTS_DIR


def get_config(env_file: Path | None = DEFAULT_ENV_FILE) -> AppConfig:
    """Build AppConfig from process environment variables with optional .env fallback."""
    file_env = _parse_env_file(env_file) if env_file is not None else {}

    def _read_setting(key: str) -> str | None:
        return os.environ.get(key, file_env.get(key))

    backend_host = (_read_setting("BACKEND_HOST") or "127.0.0.1").strip() or "127.0.0.1"
    reports_raw = (_read_setting("REPORTS_DIR") or "").strip()
    reports_dir = Path(reports_raw).resolve() if reports_raw else DEFAULT_REPORTS_DIR

    hard_max_pages = _parse_bounded_int(
        _read_setting("AUTO_HARD_MAX_PAGES"),
        default=10,
        minimum=1,
        maximum=10,
        name="AUTO_HARD_MAX_PAGES",
    )
    default_max_pages = _parse_bounded_int(
        _read_setting("AUTO_MAX_PAGES_DEFAULT"),
        default=3,
        minimum=1,
        maximum=hard_max_pages,
        name="AUTO_MAX_PAGES_DEFAULT",
    )

    return AppConfig(
        backend_host=backend_host,
        backend_port=_parse_port(_read_setting("BACKEND_PORT")),
        cors_origins=_parse_cors_origins(_read_setting("CORS_ORIGINS")),
        fixed_location=FIXED_LOCATION,
        max_request_body_bytes=_parse_max_body_bytes(_read_setting("MAX_REQUEST_BODY_BYTES")),
        log_level=_parse_log_level(_read_setting("LOG_LEVEL")),
        auto_browser=_parse_browser(_read_setting("AUTO_BROWSER")),
        auto_default_max_pages=default_max_pages,
        auto_hard_max_pages=hard_max_pages,
        auto_page_timeout_ms=_parse_bounded_int(
            _read_setting("AUTO_PAGE_TIMEOUT_MS"),
            default=20000,
            minimum=5000,
            maximum=60000,
            name="AUTO_PAGE_TIMEOUT_MS",
        ),
        auto_run_timeout_seconds=_parse_bounded_int(
            _read_setting("AUTO_RUN_TIMEOUT_SECONDS"),
            default=90,
            minimum=15,
            maximum=300,
            name="AUTO_RUN_TIMEOUT_SECONDS",
        ),
        reports_dir=reports_dir,
    )
