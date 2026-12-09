"""Single-flight background task manager for local Microsoft Edge Bing ranking runs."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
import inspect
import logging
from pathlib import Path
import threading

from app.config import AppConfig
from app.core.bing_retriever import (
    BING_LOCATION_NOTICE,
    BING_MARKET_PARAMS,
    run_local_bing_search,
)
from app.core.browser_utils import BROWSER_DISPLAY_NAMES, AutoRetrievalOutcome
from app.core.evidence_store import EvidenceStore
from app.core.url_normalizer import normalize_url
from app.schemas.ranking import (
    AUTO_TERMS_DISCLOSURE,
    AutoRankCheckRequest,
    AutoRankRunStatus,
    ProgressStepSummary,
    ScreenshotEvidence,
)

logger = logging.getLogger("google_ranking_checker.runs")


class ConcurrentRunError(RuntimeError):
    """Raised when an automatic Microsoft Bing ranking run is already active."""


@dataclass
class _RunRecord:
    run_id: str
    status: AutoRankRunStatus
    browser_key: str = "edge"
    cancel_event: threading.Event = field(default_factory=threading.Event)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


RetrieverFn = Callable[..., AutoRetrievalOutcome]


class AutoRankRunManager:
    """Coordinates non-concurrent background local Microsoft Edge Bing ranking runs."""

    def __init__(
        self,
        config: AppConfig,
        retriever_fn: RetrieverFn = run_local_bing_search,
    ) -> None:
        self.config = config
        self.evidence_store = EvidenceStore(config.reports_dir)
        self._retriever_fn = retriever_fn
        self._lock = threading.Lock()
        self._runs: dict[str, _RunRecord] = {}
        self._active_run_id: str | None = None

    def start_run(self, payload: AutoRankCheckRequest) -> AutoRankRunStatus:
        """Validate inputs, enforce single-flight lock, and spawn worker thread."""
        normalize_url(payload.website_url, allow_bare_host=True)
        effective_max_pages = min(payload.max_pages, self.config.auto_hard_max_pages)
        browser_key = payload.browser or self.config.auto_browser
        browser_display = BROWSER_DISPLAY_NAMES.get(browser_key, "Microsoft Edge")

        with self._lock:
            if self._active_run_id is not None:
                active = self._runs.get(self._active_run_id)
                if active is not None and active.status.state in {"queued", "running"}:
                    raise ConcurrentRunError(
                        "An automatic Bing search run is already in progress. Wait for completion or cancel it first."
                    )

            _, run_id, _ = self.evidence_store.create_run_dir()
            now = _now_iso()
            initial_step = ProgressStepSummary(
                timestamp=now,
                stage="queued",
                message=f"Queued local {browser_display} Bing check...",
                page_number=None,
            )
            status = AutoRankRunStatus(
                run_id=run_id,
                state="queued",
                search_engine="Microsoft Bing",
                browser_name=browser_display,
                headless=False,
                website_url=payload.website_url,
                target_keyword=payload.target_keyword,
                location=payload.location,
                market_params=dict(BING_MARKET_PARAMS),
                location_notice=BING_LOCATION_NOTICE,
                search_url=None,
                matched_title=None,
                max_pages=effective_max_pages,
                current_page=0,
                pages_scanned=0,
                current_message=initial_step.message,
                started_at=now,
                updated_at=now,
                completed_at=None,
                terms_notice=AUTO_TERMS_DISCLOSURE,
                progress_events=[initial_step],
                screenshots=[],
                result=None,
            )
            record = _RunRecord(run_id=run_id, status=status, browser_key=browser_key)
            self._runs[run_id] = record
            self._active_run_id = run_id

        worker = threading.Thread(
            target=self._execute_run_thread,
            args=(record,),
            name=f"auto-rank-{run_id}",
            daemon=True,
        )
        worker.start()
        return status.model_copy(deep=True)

    def _execute_run_thread(self, record: _RunRecord) -> None:
        run_id = record.run_id

        with self._lock:
            record.status.state = "running"
            record.status.updated_at = _now_iso()

        def on_progress(step: ProgressStepSummary, scanned_so_far: int) -> None:
            with self._lock:
                # Ignore late events if run already finalized by cancel
                if record.status.state in {"completed", "blocked", "cancelled", "error"}:
                    return
                record.status.progress_events.append(step)
                record.status.current_message = step.message
                if step.page_number is not None:
                    record.status.current_page = step.page_number
                record.status.pages_scanned = scanned_so_far
                record.status.updated_at = step.timestamp

        retriever_kwargs: dict[str, object] = {
            "run_id": run_id,
            "website_url": record.status.website_url,
            "target_keyword": record.status.target_keyword,
            "max_pages": record.status.max_pages,
            "page_timeout_ms": self.config.auto_page_timeout_ms,
            "run_timeout_seconds": self.config.auto_run_timeout_seconds,
            "evidence_store": self.evidence_store,
            "cancel_event": record.cancel_event,
            "on_progress": on_progress,
        }
        sig_params = inspect.signature(self._retriever_fn).parameters
        if "browser" in sig_params:
            retriever_kwargs["browser"] = record.browser_key
        outcome = self._retriever_fn(**retriever_kwargs)

        finished_at = _now_iso()
        with self._lock:
            record.status.state = outcome.state  # type: ignore[assignment]
            record.status.search_engine = outcome.search_engine
            record.status.matched_title = outcome.matched_title
            record.status.search_url = outcome.search_url
            if outcome.market_params:
                record.status.market_params = outcome.market_params
            if outcome.location_notice:
                record.status.location_notice = outcome.location_notice
            record.status.pages_scanned = outcome.pages_scanned
            record.status.blocked_reason = outcome.blocked_reason
            record.status.error_detail = outcome.error_detail
            record.status.screenshots = outcome.screenshots
            record.status.result = outcome.result
            record.status.completed_at = finished_at
            record.status.updated_at = finished_at
            if outcome.state == "completed" and outcome.result is not None:
                record.status.current_message = "Bing ranking check complete."
            elif outcome.state == "blocked":
                record.status.current_message = (
                    outcome.blocked_reason or "Microsoft Bing blocked automated scanning."
                )
            elif outcome.state == "cancelled":
                record.status.current_message = "Cancelled by user."
            else:
                record.status.current_message = (
                    outcome.error_detail or "Automatic retrieval failed."
                )

            if self._active_run_id == run_id:
                self._active_run_id = None

            snapshot_payload = record.status.model_dump(mode="json")

        try:
            self.evidence_store.write_result_json(run_id, snapshot_payload)
        except Exception as exc:
            logger.warning("Failed writing result.json for %s: %s", run_id, exc)

    def get_run(self, run_id: str) -> AutoRankRunStatus | None:
        """Return thread-safe snapshot copy of a run status if known."""
        with self._lock:
            record = self._runs.get(run_id)
            if record is None:
                return None
            return record.status.model_copy(deep=True)

    def cancel_run(self, run_id: str) -> AutoRankRunStatus | None:
        """Signal an active run to cancel cleanly and return updated status."""
        with self._lock:
            record = self._runs.get(run_id)
            if record is None:
                return None
            record.cancel_event.set()
            if record.status.state in {"queued", "running"}:
                now = _now_iso()
                step = ProgressStepSummary(
                    timestamp=now,
                    stage="cancelling",
                    message=f"Cancelling local {record.status.browser_name} run...",
                    page_number=record.status.current_page or None,
                )
                record.status.progress_events.append(step)
                record.status.current_message = step.message
                record.status.updated_at = now
            return record.status.model_copy(deep=True)

    def get_screenshot_path(self, run_id: str, filename: str) -> Path | None:
        """Safely resolve captured PNG path for an existing run."""
        with self._lock:
            if run_id not in self._runs and self.evidence_store.get_run_dir(run_id) is None:
                return None
        return self.evidence_store.resolve_existing_screenshot(run_id, filename)
