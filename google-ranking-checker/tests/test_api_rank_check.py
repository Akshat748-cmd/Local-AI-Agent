"""API integration tests for isolated Google Ranking Checker FastAPI service."""

import asyncio
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import AppConfig, get_config
from app.main import RequestBodyLimitMiddleware, create_app


def test_health_endpoint_returns_fixed_jaipur_location() -> None:
    app = create_app()
    with TestClient(app) as client:
        res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {
        "status": "ok",
        "service": "google-ranking-checker",
        "fixed_location": "Jaipur, Rajasthan, India",
    }


def test_rank_check_success_not_found_and_blocked_responses() -> None:
    app = create_app()
    with TestClient(app) as client:
        # 1. Success on Page 2 after 3 results on Page 1 -> Rank #5
        ok_res = client.post(
            "/api/rank-check",
            json={
                "website_url": "https://www.jaipurcraft.in",
                "target_keyword": "handicrafts jaipur",
                "location": "Jaipur, Rajasthan, India",
                "pages": [
                    {
                        "page_number": 1,
                        "status": "captured",
                        "result_urls": [
                            "https://other1.in/",
                            "https://other2.in/",
                            "https://other3.in/",
                        ],
                    },
                    {
                        "page_number": 2,
                        "status": "captured",
                        "result_urls": [
                            "https://other4.in/",
                            "https://shop.jaipurcraft.in/brass",
                        ],
                    },
                ],
            },
        )
        assert ok_res.status_code == 200
        ok_body = ok_res.json()
        assert ok_body["status"] == "success"
        assert ok_body["matched"] is True
        assert ok_body["absolute_position"] == 5
        assert ok_body["absolute_position_known"] is True
        assert ok_body["matched_page"] == 2
        assert ok_body["position_on_page"] == 2
        assert ok_body["matching_url"] == "https://shop.jaipurcraft.in/brass"

        # 2. Not found across contiguous captured pages (including empty page 2)
        nf_res = client.post(
            "/api/rank-check",
            json={
                "website_url": "jaipurcraft.in",
                "target_keyword": "handicrafts jaipur",
                "pages": [
                    {
                        "page_number": 1,
                        "status": "captured",
                        "result_urls": ["https://jaipurcraft.in.fake.com/"],
                    },
                    {
                        "page_number": 2,
                        "status": "captured",
                        "result_urls": [],
                    },
                ],
            },
        )
        assert nf_res.status_code == 200
        nf_body = nf_res.json()
        assert nf_body["status"] == "not_found"
        assert nf_body["matched"] is False
        assert nf_body["absolute_position"] is None

        # 3. Blocked before match -> status="blocked", matched=True, absolute_position=None
        blk_res = client.post(
            "/api/rank-check",
            json={
                "website_url": "https://jaipurcraft.in",
                "target_keyword": "handicrafts jaipur",
                "pages": [
                    {"page_number": 1, "status": "blocked", "result_urls": []},
                    {
                        "page_number": 2,
                        "status": "captured",
                        "result_urls": ["https://jaipurcraft.in/about"],
                    },
                ],
            },
        )
        assert blk_res.status_code == 200
        blk_body = blk_res.json()
        assert blk_body["status"] == "blocked"
        assert blk_body["matched"] is True
        assert blk_body["matched_page"] == 2
        assert blk_body["position_on_page"] == 1
        assert blk_body["absolute_position"] is None
        assert blk_body["absolute_position_known"] is False


def test_api_validation_errors_invalid_sequence_urls_location_and_oversized() -> None:
    app = create_app()
    with TestClient(app) as client:
        # Wrong fixed location
        bad_loc = client.post(
            "/api/rank-check",
            json={
                "website_url": "https://acme.in",
                "target_keyword": "seo",
                "location": "Delhi, India",
                "pages": [{"page_number": 1, "status": "captured", "result_urls": []}],
            },
        )
        assert bad_loc.status_code == 422

        # Duplicate page number
        dup_page = client.post(
            "/api/rank-check",
            json={
                "website_url": "https://acme.in",
                "target_keyword": "seo",
                "pages": [
                    {"page_number": 1, "status": "captured", "result_urls": []},
                    {"page_number": 1, "status": "captured", "result_urls": []},
                ],
            },
        )
        assert dup_page.status_code == 422

        # Page number 0
        zero_page = client.post(
            "/api/rank-check",
            json={
                "website_url": "https://acme.in",
                "target_keyword": "seo",
                "pages": [{"page_number": 0, "status": "captured", "result_urls": []}],
            },
        )
        assert zero_page.status_code == 422

        # Invalid website URL
        bad_site = client.post(
            "/api/rank-check",
            json={
                "website_url": "javascript:alert(1)",
                "target_keyword": "seo",
                "pages": [{"page_number": 1, "status": "captured", "result_urls": []}],
            },
        )
        assert bad_site.status_code == 422

        # Invalid supplied result URL
        bad_serp_url = client.post(
            "/api/rank-check",
            json={
                "website_url": "https://acme.in",
                "target_keyword": "seo",
                "pages": [
                    {
                        "page_number": 1,
                        "status": "captured",
                        "result_urls": ["not a valid url"],
                    }
                ],
            },
        )
        assert bad_serp_url.status_code == 422

        # Empty keyword
        empty_kw = client.post(
            "/api/rank-check",
            json={
                "website_url": "https://acme.in",
                "target_keyword": "   ",
                "pages": [{"page_number": 1, "status": "captured", "result_urls": []}],
            },
        )
        assert empty_kw.status_code == 422

        # Extra unallowed field
        extra_field = client.post(
            "/api/rank-check",
            json={
                "website_url": "https://acme.in",
                "target_keyword": "seo",
                "match_mode": "exact_url",
                "pages": [{"page_number": 1, "status": "captured", "result_urls": []}],
            },
        )
        assert extra_field.status_code == 422

        # Oversized request (> 64 KiB default)
        huge_kw = "a" * 70000
        oversized = client.post(
            "/api/rank-check",
            json={
                "website_url": "https://acme.in",
                "target_keyword": huge_kw,
                "pages": [{"page_number": 1, "status": "captured", "result_urls": []}],
            },
        )
        assert oversized.status_code == 413


def test_cors_allows_isolated_frontend_and_blocks_external_origin() -> None:
    app = create_app()
    with TestClient(app) as client:
        allowed = client.get(
            "/api/health",
            headers={"Origin": "http://127.0.0.1:3001"},
        )
        blocked = client.get(
            "/api/health",
            headers={"Origin": "https://evil.example"},
        )
    assert allowed.headers.get("access-control-allow-origin") == "http://127.0.0.1:3001"
    assert "access-control-allow-origin" not in blocked.headers


def test_chunked_missing_content_length_and_invalid_header_rejected() -> None:
    app = create_app(AppConfig(max_request_body_bytes=1024))
    payload = json.dumps(
        {
            "website_url": "https://acme.in",
            "target_keyword": "seo " + ("x" * 1500),
            "pages": [{"page_number": 1, "status": "captured", "result_urls": []}],
        }
    ).encode("utf-8")

    # Send streaming generator -> httpx omits Content-Length and sends chunked body
    def chunk_stream():
        for i in range(0, len(payload), 256):
            yield payload[i : i + 256]

    with TestClient(app) as client:
        chunked_res = client.post(
            "/api/rank-check",
            content=chunk_stream(),
            headers={"Content-Type": "application/json"},
        )
    assert chunked_res.status_code == 413
    assert "1024 bytes" in chunked_res.json()["detail"]

    # Spoofed/smaller Content-Length header vs streamed chunks must still trigger 413 at ASGI layer
    async def _run_asgi_spoof_and_bad_header_checks() -> None:
        async def noop_app(scope, receive, send):
            while True:
                msg = await receive()
                if not msg.get("more_body", False):
                    break

        middleware = RequestBodyLimitMiddleware(noop_app, max_bytes=1024)

        sent_bad_header = []

        async def _send_bad(msg):
            sent_bad_header.append(msg)

        async def _recv_empty():
            return {"type": "http.request", "body": b"", "more_body": False}

        await middleware(
            {
                "type": "http",
                "method": "POST",
                "headers": [(b"content-length", b"not-an-integer")],
            },
            _recv_empty,
            _send_bad,
        )
        assert sent_bad_header[0]["status"] == 400

        # Misleading small Content-Length=10 while actually streaming 1500 bytes
        chunks = iter(
            [
                {"type": "http.request", "body": b"a" * 600, "more_body": True},
                {"type": "http.request", "body": b"b" * 600, "more_body": True},
                {"type": "http.request", "body": b"c" * 600, "more_body": False},
            ]
        )
        sent_spoof = []

        async def _recv_spoof():
            return next(chunks)

        async def _send_spoof(msg):
            sent_spoof.append(msg)

        await middleware(
            {
                "type": "http",
                "method": "POST",
                "headers": [(b"content-length", b"10")],
            },
            _recv_spoof,
            _send_spoof,
        )
        assert sent_spoof[0]["status"] == 413

    asyncio.run(_run_asgi_spoof_and_bad_header_checks())


def test_config_dotenv_loading_precedence_and_port_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        'BACKEND_HOST="127.0.0.1"\nBACKEND_PORT=8015\nMAX_REQUEST_BODY_BYTES=4096\nLOG_LEVEL="DEBUG"\n',
        encoding="utf-8",
    )
    monkeypatch.delenv("BACKEND_PORT", raising=False)
    monkeypatch.delenv("MAX_REQUEST_BODY_BYTES", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)

    cfg = get_config(env_file=env_file)
    assert cfg.backend_host == "127.0.0.1"
    assert cfg.backend_port == 8015
    assert cfg.max_request_body_bytes == 4096
    assert cfg.log_level == "DEBUG"

    # Process environment overrides .env
    monkeypatch.setenv("BACKEND_PORT", "8022")
    assert get_config(env_file=env_file).backend_port == 8022

    # Invalid ports and body limits raise ValueError cleanly
    monkeypatch.setenv("BACKEND_PORT", "0")
    with pytest.raises(ValueError, match="1 and 65535"):
        get_config(env_file=env_file)

    monkeypatch.setenv("BACKEND_PORT", "65536")
    with pytest.raises(ValueError, match="1 and 65535"):
        get_config(env_file=env_file)

    monkeypatch.setenv("BACKEND_PORT", "8001")
    monkeypatch.setenv("MAX_REQUEST_BODY_BYTES", "256")
    with pytest.raises(ValueError, match="1024"):
        get_config(env_file=env_file)
