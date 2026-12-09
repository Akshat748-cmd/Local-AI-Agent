"""Phase 4 tests for ToolExecutor, execution APIs, and SSRF-safe web.fetch_page."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.core.task_manager import ApprovalConflictError, TaskManager
from app.llm import OllamaClient
from app.main import create_app
from app.schemas.tasks import PlanStep, TaskStatus
from app.tools.web_fetch import (
    WebFetchArgs,
    WebFetchSecurityError,
    WebPageFetcher,
    validate_public_url,
)


def _public_dns(hostname: str, port: int) -> list[str]:
    return ["93.184.216.34"]


def _web_plan_ollama_response(url: str = "https://example.com") -> dict:
    plan_json = {
        "objective": f"Analyze website {url}",
        "steps": [
            {
                "step_number": 1,
                "title": "Fetch and analyze page",
                "description": "Retrieve public HTML page and extract metadata.",
                "tool_name": "web.fetch_page",
                "arguments": {"url": url, "context": "Analyze target site"},
                "risk_level": "medium",
            }
        ],
        "required_tools": [
            {
                "tool_name": "web.fetch_page",
                "purpose": "Analyze public web page",
                "risk_level": "medium",
                "required_arguments": {"url": url},
            }
        ],
        "missing_information": [],
        "clarification_questions": [],
        "risk_classification": "medium",
    }
    return {
        "model": "qwen3:1.7b",
        "message": {"role": "assistant", "content": json.dumps(plan_json)},
        "done": True,
    }


def _build_client(
    web_handler,
    *,
    dns_resolver=_public_dns,
    url: str = "https://example.com",
    max_response_bytes: int = 1_048_576,
    max_redirects: int = 3,
) -> tuple[TestClient, TaskManager]:
    settings = Settings(app_env="test", ollama_model="qwen3:1.7b")
    ollama = OllamaClient(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json=_web_plan_ollama_response(url))
        ),
    )
    fetcher = WebPageFetcher(
        dns_resolver=dns_resolver,
        transport=httpx.MockTransport(web_handler),
        max_response_bytes=max_response_bytes,
        max_redirects=max_redirects,
    )
    manager = TaskManager()
    app = create_app(
        settings=settings,
        ollama_client=ollama,
        task_manager=manager,
        web_fetcher=fetcher,
    )
    return TestClient(app), manager


def test_successful_approved_website_execution_and_extraction_accuracy() -> None:
    """Approved web.fetch_page task executes sequentially and extracts accurate HTML metadata."""
    html_doc = """<!doctype html>
    <html>
      <head>
        <title>Example Domain Title</title>
        <meta name="description" content="Concise example summary." />
        <style>body { color: red; }</style>
      </head>
      <body>
        <h1>Main Heading</h1>
        <h2>Section One</h2>
        <h3>Subsection A</h3>
        <script>console.log("should_not_appear");</script>
        <p>Readable paragraph content here.</p>
      </body>
    </html>
    """

    def web_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html; charset=utf-8"},
            text=html_doc,
        )

    client, _ = _build_client(web_handler)
    with client:
        created = client.post(
            "/api/tasks/plan",
            json={"instruction": "Analyze https://example.com"},
        )
        assert created.status_code == 201
        plan = created.json()["plan"]
        task_id = plan["task_id"]

        approved = client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": 1, "plan_hash": plan["plan_hash"]},
        )
        assert approved.status_code == 200

        executed = client.post(
            f"/api/tasks/{task_id}/execute",
            json={"plan_version": 1, "plan_hash": plan["plan_hash"]},
        )
        assert executed.status_code == 200
        body = executed.json()
        assert body["plan"]["status"] == TaskStatus.COMPLETED.value
        assert body["execution"]["status"] == TaskStatus.COMPLETED.value

        step_res = body["execution"]["step_results"][0]
        assert step_res["status"] == "COMPLETED"
        output = step_res["output"]
        assert output["requested_url"] == "https://example.com"
        assert output["final_url"] == "https://example.com"
        assert output["http_status"] == 200
        assert output["page_title"] == "Example Domain Title"
        assert output["meta_description"] == "Concise example summary."
        assert output["headings"]["h1"] == ["Main Heading"]
        assert output["headings"]["h2"] == ["Section One"]
        assert output["headings"]["h3"] == ["Subsection A"]
        assert "Readable paragraph content here." in output["readable_text"]
        assert "should_not_appear" not in output["readable_text"]
        assert "color: red" not in output["readable_text"]
        assert output["content_length"] == len(html_doc.encode("utf-8"))
        assert "extracted_at" in output

        # Execution status, step results, and logs endpoints
        exec_resp = client.get(f"/api/tasks/{task_id}/execution")
        steps_resp = client.get(f"/api/tasks/{task_id}/steps")
        logs_resp = client.get(f"/api/tasks/{task_id}/logs")
        assert exec_resp.status_code == 200
        assert steps_resp.status_code == 200
        assert logs_resp.status_code == 200
        assert len(steps_resp.json()["steps"]) == 1
        log_events = [entry["event"] for entry in logs_resp.json()["logs"]]
        assert "execution_started" in log_events
        assert "step_started" in log_events
        assert "step_completed" in log_events
        assert "execution_completed" in log_events


def test_unapproved_stale_modified_and_duplicate_execution_rejected() -> None:
    """Backend blocks unapproved, stale-version, tampered-arg, and duplicate execution."""
    call_count = 0

    def web_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            text="<html><title>OK</title><body><p>Hello</p></body></html>",
        )

    client, manager = _build_client(web_handler)
    with client:
        created = client.post("/api/tasks/plan", json={"instruction": "Analyze https://example.com"})
        v1 = created.json()["plan"]
        task_id = v1["task_id"]

        # 1. Unapproved execution blocked (403)
        unapproved = client.post(f"/api/tasks/{task_id}/execute")
        assert unapproved.status_code == 403
        assert call_count == 0

        # 2. Approve v1, then modify step arguments -> invalidates approval
        client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": 1, "plan_hash": v1["plan_hash"]},
        )
        v2 = manager.modify_plan(
            task_id,
            steps=[
                PlanStep(
                    step_number=1,
                    title="Fetch changed URL",
                    description="Fetch modified target.",
                    tool_name="web.fetch_page",
                    arguments={"url": "https://example.org"},
                    risk_level="medium",
                )
            ],
            reason="URL changed",
        ).plan

        stale_exec = client.post(
            f"/api/tasks/{task_id}/execute",
            json={"plan_version": 1, "plan_hash": v1["plan_hash"]},
        )
        assert stale_exec.status_code == 403
        assert call_count == 0

        # 3. Approve v2, reject mismatched step_arguments on /execute
        client.post(
            f"/api/tasks/{task_id}/approve",
            json={"plan_version": 2, "plan_hash": v2.plan_hash},
        )
        bad_arg_exec = client.post(
            f"/api/tasks/{task_id}/execute",
            json={
                "plan_version": 2,
                "plan_hash": v2.plan_hash,
                "step_arguments": [{"url": "https://evil.example"}],
            },
        )
        assert bad_arg_exec.status_code == 409
        assert call_count == 0

        # 4. Execute valid v2
        ok_exec = client.post(
            f"/api/tasks/{task_id}/execute",
            json={"plan_version": 2, "plan_hash": v2.plan_hash},
        )
        assert ok_exec.status_code == 200
        assert ok_exec.json()["plan"]["status"] == "COMPLETED"
        assert call_count == 1

        # 5. Duplicate execution blocked (409)
        dup_exec = client.post(
            f"/api/tasks/{task_id}/execute",
            json={"plan_version": 2, "plan_hash": v2.plan_hash},
        )
        assert dup_exec.status_code == 409
        assert call_count == 1

        # 6. Duplicate step recording blocked
        with pytest.raises(ApprovalConflictError):
            manager.record_step_started(task_id, 1)


@pytest.mark.parametrize(
    "blocked_url",
    [
        "file:///C:/Windows/win.ini",
        "ftp://example.com/resource",
        "http://user:pass@example.com/",
        "http://localhost:8000/api/health",
        "http://sub.localhost/test",
        "http://127.0.0.1:8000/api/health",
        "http://[::1]:8000/",
        "http://[::ffff:127.0.0.1]/",
        "http://10.0.0.5/",
        "http://172.16.0.10/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://100.64.0.1/",
        "http://printer.local/",
    ],
)
def test_ssrf_and_private_ip_rejection(blocked_url: str) -> None:
    """SSRF validator blocks non-HTTP(S), localhost, metadata, and private/reserved IPs."""
    with pytest.raises(WebFetchSecurityError):
        validate_public_url(blocked_url, dns_resolver=_public_dns)


def test_dns_resolving_to_private_ip_is_blocked() -> None:
    """Domain whose DNS resolves to a private or loopback IP is rejected before HTTP."""
    with pytest.raises(WebFetchSecurityError):
        validate_public_url(
            "https://rebind.example.com",
            dns_resolver=lambda host, port: ["10.10.0.1"],
        )


def test_redirect_to_private_ip_blocked_and_public_redirect_allowed() -> None:
    """Redirects to private/loopback targets are blocked; public redirects succeed."""
    seen_urls: list[str] = []

    def malicious_redirect_handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(
            302,
            headers={"Location": "http://127.0.0.1:8000/internal"},
        )

    client1, _ = _build_client(malicious_redirect_handler)
    with client1:
        p1 = client1.post("/api/tasks/plan", json={"instruction": "Analyze https://example.com"}).json()["plan"]
        client1.post(f"/api/tasks/{p1['task_id']}/approve", json={"plan_version": 1})
        res1 = client1.post(f"/api/tasks/{p1['task_id']}/execute")

    assert res1.status_code == 200
    assert res1.json()["plan"]["status"] == "FAILED"
    assert "blocked" in res1.json()["execution"]["error"].lower()
    assert seen_urls == ["https://example.com"]

    def valid_redirect_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://example.com":
            return httpx.Response(
                301,
                headers={"Location": "https://www.example.org/final"},
            )
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            text="<html><title>Final Page</title><body><p>Arrived</p></body></html>",
        )

    client2, _ = _build_client(valid_redirect_handler)
    with client2:
        p2 = client2.post("/api/tasks/plan", json={"instruction": "Analyze https://example.com"}).json()["plan"]
        client2.post(f"/api/tasks/{p2['task_id']}/approve", json={"plan_version": 1})
        res2 = client2.post(f"/api/tasks/{p2['task_id']}/execute")

    assert res2.json()["plan"]["status"] == "COMPLETED"
    out2 = res2.json()["execution"]["step_results"][0]["output"]
    assert out2["final_url"] == "https://www.example.org/final"
    assert out2["page_title"] == "Final Page"


def test_timeout_marks_task_needs_review() -> None:
    """Network timeout transitions task to NEEDS_REVIEW instead of retrying blindly."""

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Read timed out", request=request)

    client, _ = _build_client(timeout_handler)
    with client:
        plan = client.post("/api/tasks/plan", json={"instruction": "Analyze https://example.com"}).json()["plan"]
        client.post(f"/api/tasks/{plan['task_id']}/approve", json={"plan_version": 1})
        res = client.post(f"/api/tasks/{plan['task_id']}/execute")

    assert res.status_code == 200
    data = res.json()
    assert data["plan"]["status"] == TaskStatus.NEEDS_REVIEW.value
    assert data["execution"]["step_results"][0]["status"] == "NEEDS_REVIEW"
    assert "timed out" in data["execution"]["error"].lower()


def test_oversized_response_and_invalid_content_type_rejected() -> None:
    """Oversized bodies and non-HTML Content-Types fail cleanly."""

    def oversized_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html"},
            content=b"<html><body>" + (b"x" * 2048) + b"</body></html>",
        )

    client_big, _ = _build_client(oversized_handler, max_response_bytes=512)
    with client_big:
        p_big = client_big.post("/api/tasks/plan", json={"instruction": "Analyze https://example.com"}).json()["plan"]
        client_big.post(f"/api/tasks/{p_big['task_id']}/approve", json={"plan_version": 1})
        r_big = client_big.post(f"/api/tasks/{p_big['task_id']}/execute")

    assert r_big.json()["plan"]["status"] == "FAILED"
    assert "bytes limit" in r_big.json()["execution"]["error"].lower()

    def json_ct_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "application/json"},
            json={"hello": "world"},
        )

    client_ct, _ = _build_client(json_ct_handler)
    with client_ct:
        p_ct = client_ct.post("/api/tasks/plan", json={"instruction": "Analyze https://example.com"}).json()["plan"]
        client_ct.post(f"/api/tasks/{p_ct['task_id']}/approve", json={"plan_version": 1})
        r_ct = client_ct.post(f"/api/tasks/{p_ct['task_id']}/execute")

    assert r_ct.json()["plan"]["status"] == "FAILED"
    assert "content-type" in r_ct.json()["execution"]["error"].lower()
