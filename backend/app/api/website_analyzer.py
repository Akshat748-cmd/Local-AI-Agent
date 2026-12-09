"""Approval-gated Website Intelligence API routes."""

from fastapi import APIRouter, HTTPException, Request, status

from app.core.executor import ToolExecutor
from app.core.planner import GeneratedPlanDraft
from app.core.task_manager import TaskManager, TaskManagerError
from app.core.website_analyzer import WebsiteAnalyzerService
from app.core.website_store import WebsiteAnalysisStore
from app.llm import OllamaClient
from app.schemas.tasks import PlanStep, TaskDetailResponse, ToolRequirement
from app.schemas.website import (
    WebsiteAnalysisListResponse,
    WebsiteAnalysisReport,
    WebsiteExecuteRequest,
    WebsiteExecuteResponse,
    WebsitePlanRequest,
)
from app.tools.web_fetch import (
    WebFetchResult,
    WebFetchSecurityError,
    WebPageFetcher,
    validate_public_url,
)

router = APIRouter(prefix="/website-analyzer", tags=["website-analyzer"])


@router.post("/plan", response_model=TaskDetailResponse, status_code=status.HTTP_201_CREATED)
def plan_website_analysis(
    payload: WebsitePlanRequest,
    request: Request,
) -> TaskDetailResponse:
    """Create an explicit human-approval-required task plan for a validated public URL."""
    web_fetcher: WebPageFetcher = request.app.state.web_fetcher
    task_manager: TaskManager = request.app.state.task_manager
    ollama_client: OllamaClient = request.app.state.ollama_client

    raw_url = payload.url.strip()
    if not raw_url:
        raise HTTPException(status_code=422, detail="Website URL cannot be empty.")

    try:
        validated_url = validate_public_url(
            raw_url,
            dns_resolver=web_fetcher._dns_resolver,
        )
    except WebFetchSecurityError as exc:
        raise HTTPException(status_code=403, detail=exc.message) from exc

    draft = GeneratedPlanDraft(
        objective=f"Fetch and analyze website: {validated_url}",
        steps=[
            PlanStep(
                step_number=1,
                title="Fetch public website HTML",
                description=(
                    f"Fetch {validated_url} using registered tool web.fetch_page "
                    "with SSRF validation, DNS IP pinning, and untrusted-data framing."
                ),
                tool_name="web.fetch_page",
                arguments={"url": validated_url},
                risk_level="medium",
            )
        ],
        required_tools=[
            ToolRequirement(
                tool_name="web.fetch_page",
                purpose="Fetch public HTML page content and metadata safely.",
                risk_level="medium",
                required_arguments={"url": validated_url},
            )
        ],
        missing_information=[],
        clarification_questions=[],
        risk_classification="medium",
        needs_review=False,
        model_name=ollama_client.model,
    )

    return task_manager.create_task_from_draft(
        f"Analyze website URL: {validated_url}",
        draft,
    )


@router.post("/tasks/{task_id}/execute", response_model=WebsiteExecuteResponse)
async def execute_website_analysis_task(
    task_id: str,
    request: Request,
    payload: WebsiteExecuteRequest | None = None,
) -> WebsiteExecuteResponse:
    """Execute an approved web.fetch_page task and run local Ollama post-processing."""
    executor: ToolExecutor = request.app.state.executor
    analyzer: WebsiteAnalyzerService = request.app.state.website_analyzer
    store: WebsiteAnalysisStore = request.app.state.website_store

    try:
        detail = await executor.execute_task(
            task_id,
            plan_version=payload.plan_version if payload is not None else None,
            plan_hash=payload.plan_hash if payload is not None else None,
        )
    except TaskManagerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    if detail.execution is None or detail.execution.status != "COMPLETED":
        return WebsiteExecuteResponse(task_detail=detail, report=None)

    fetch_step = next(
        (
            sr
            for sr in detail.execution.step_results
            if sr.tool_name == "web.fetch_page" and sr.status == "COMPLETED" and sr.output is not None
        ),
        None,
    )
    if fetch_step is None or fetch_step.output is None:
        return WebsiteExecuteResponse(task_detail=detail, report=None)

    extracted = WebFetchResult.model_validate(fetch_step.output)
    outcome = await analyzer.analyze(extracted)
    report = store.save_report(
        task_id=task_id,
        extracted=extracted,
        outcome=outcome,
    )
    return WebsiteExecuteResponse(task_detail=detail, report=report)


@router.get("/analyses", response_model=WebsiteAnalysisListResponse)
def list_website_analyses(request: Request) -> WebsiteAnalysisListResponse:
    """List persisted single-page Website Intelligence reports newest first."""
    store: WebsiteAnalysisStore = request.app.state.website_store
    return WebsiteAnalysisListResponse(analyses=store.list_analyses())


@router.get("/analyses/{analysis_id}", response_model=WebsiteAnalysisReport)
def get_website_analysis(analysis_id: str, request: Request) -> WebsiteAnalysisReport:
    """Retrieve a saved Website Intelligence report by analysis_id."""
    store: WebsiteAnalysisStore = request.app.state.website_store
    report = store.get_analysis(analysis_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"Analysis '{analysis_id}' not found.")
    return report


@router.get("/tasks/{task_id}/report", response_model=WebsiteAnalysisReport)
def get_website_analysis_by_task(task_id: str, request: Request) -> WebsiteAnalysisReport:
    """Retrieve the persisted Website Intelligence report linked to a completed task."""
    store: WebsiteAnalysisStore = request.app.state.website_store
    report = store.get_by_task(task_id)
    if report is None:
        raise HTTPException(
            status_code=404,
            detail=f"No website analysis report exists for task '{task_id}'.",
        )
    return report
