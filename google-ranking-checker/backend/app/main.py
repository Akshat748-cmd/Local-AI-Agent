"""FastAPI application entrypoint for isolated Google Ranking Checker MVP."""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.routes import router as rank_router
from app.config import AppConfig, get_config
from app.core.run_manager import AutoRankRunManager

logger = logging.getLogger("google_ranking_checker")


def _configure_logging(level_name: str) -> None:
    """Configure minimal structured-style stdlib logging for the isolated backend."""
    level = getattr(logging, level_name, logging.INFO)
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=level,
            format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        )
    logger.setLevel(level)


class RequestBodyLimitMiddleware:
    """Pure ASGI middleware enforcing max request body bytes before unbounded buffering."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        content_length_values = [
            value.decode("latin-1").strip()
            for name, value in scope.get("headers", [])
            if name.lower() == b"content-length"
        ]

        if content_length_values:
            try:
                parsed_lengths = [int(raw) for raw in content_length_values]
            except ValueError:
                response = JSONResponse(
                    status_code=400,
                    content={"detail": "Invalid Content-Length header."},
                )
                await response(scope, receive, send)
                return

            if len(set(parsed_lengths)) > 1 or any(val < 0 for val in parsed_lengths):
                response = JSONResponse(
                    status_code=400,
                    content={"detail": "Invalid Content-Length header."},
                )
                await response(scope, receive, send)
                return

            if parsed_lengths[0] > self.max_bytes:
                logger.warning(
                    "Rejected request via Content-Length exceeding cap (method=%s max_bytes=%d)",
                    method,
                    self.max_bytes,
                )
                response = JSONResponse(
                    status_code=413,
                    content={"detail": f"Request body exceeds {self.max_bytes} bytes limit."},
                )
                await response(scope, receive, send)
                return

        if method not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return

        chunks: list[bytes] = []
        total_bytes = 0
        more_body = True

        while more_body:
            message = await receive()
            msg_type = message.get("type")
            if msg_type == "http.disconnect":
                return
            if msg_type != "http.request":
                continue

            chunk = message.get("body", b"")
            total_bytes += len(chunk)
            if total_bytes > self.max_bytes:
                logger.warning(
                    "Aborted streamed/chunked request exceeding cap (method=%s max_bytes=%d)",
                    method,
                    self.max_bytes,
                )
                response = JSONResponse(
                    status_code=413,
                    content={"detail": f"Request body exceeds {self.max_bytes} bytes limit."},
                )
                await response(scope, receive, send)
                return

            if chunk:
                chunks.append(chunk)
            more_body = bool(message.get("more_body", False))

        buffered_body = b"".join(chunks)
        body_sent = False

        async def replay_receive() -> Message:
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": buffered_body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


def create_app(
    config: AppConfig | None = None,
    run_manager: AutoRankRunManager | None = None,
) -> FastAPI:
    """Build the FastAPI application instance with strict localhost CORS and body caps."""
    resolved_config = config or get_config()
    _configure_logging(resolved_config.log_level)

    app = FastAPI(
        title="Google Ranking Checker MVP",
        version="0.1.0",
    )
    app.state.config = resolved_config
    app.state.run_manager = run_manager or AutoRankRunManager(resolved_config)

    app.add_middleware(
        RequestBodyLimitMiddleware,
        max_bytes=resolved_config.max_request_body_bytes,
    )
    # CORSMiddleware added last so it wraps RequestBodyLimitMiddleware and adds CORS headers to 413 responses.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_config.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Accept"],
    )

    app.include_router(rank_router)
    logger.info(
        "Initialized Google Ranking Checker API (host=%s port=%d location=%s max_body_bytes=%d)",
        resolved_config.backend_host,
        resolved_config.backend_port,
        resolved_config.fixed_location,
        resolved_config.max_request_body_bytes,
    )
    return app


app = create_app()
