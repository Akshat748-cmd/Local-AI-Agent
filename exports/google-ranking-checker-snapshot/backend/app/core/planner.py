"""Modular agent planner service using local Ollama and strict Pydantic validation."""

from dataclasses import dataclass
import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.logging import get_logger
from app.llm import OllamaClient
from app.schemas.tasks import PlanStep, RiskLevel, ToolRequirement
from app.tools.registry import format_tools_for_prompt, get_registered_tool

logger = get_logger(__name__)

_RISK_ORDER: dict[RiskLevel, int] = {"low": 1, "medium": 2, "high": 3}
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class PlannerValidationError(Exception):
    """Raised when untrusted model output fails structural or tool validation."""

    def __init__(self, message: str = "Model generated an invalid or incomplete plan.") -> None:
        super().__init__(message)
        self.message = message


class _ModelStepDraft(BaseModel):
    """Untrusted step draft parsed from model JSON output."""

    model_config = ConfigDict(extra="ignore")

    step_number: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(..., min_length=1, max_length=1000)
    tool_name: str | None = Field(default=None, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
    risk_level: RiskLevel = "low"


class _ModelToolDraft(BaseModel):
    """Untrusted tool requirement parsed from model JSON output."""

    model_config = ConfigDict(extra="ignore")

    tool_name: str = Field(..., min_length=1, max_length=128)
    purpose: str = Field(..., min_length=1, max_length=500)
    risk_level: RiskLevel = "low"
    required_arguments: dict[str, Any] = Field(default_factory=dict)


class _ModelPlanDraft(BaseModel):
    """Untrusted plan draft parsed from model JSON output; ignores status/approval fields."""

    model_config = ConfigDict(extra="ignore")

    objective: str = Field(..., min_length=1, max_length=500)
    steps: list[_ModelStepDraft] = Field(default_factory=list)
    required_tools: list[_ModelToolDraft] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    clarification_questions: list[str] = Field(default_factory=list)
    risk_classification: RiskLevel = "low"


@dataclass(frozen=True)
class GeneratedPlanDraft:
    """Validated, sanitized plan draft ready for TaskManager state creation."""

    objective: str
    steps: list[PlanStep]
    required_tools: list[ToolRequirement]
    missing_information: list[str]
    clarification_questions: list[str]
    risk_classification: RiskLevel
    needs_review: bool
    model_name: str


def _max_risk(a: RiskLevel, b: RiskLevel) -> RiskLevel:
    return a if _RISK_ORDER[a] >= _RISK_ORDER[b] else b


def _extract_json_payload(raw_text: str) -> Any:
    """Parse JSON from model output, stripping optional markdown fences."""
    cleaned = _CODE_FENCE_RE.sub("", raw_text.strip()).strip()
    try:
        return json.loads(cleaned)
    except ValueError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except ValueError as exc:
                raise PlannerValidationError("Model output was not valid JSON.") from exc
        raise PlannerValidationError("Model output did not contain a JSON plan object.")


class AgentPlanner:
    """Generates and strictly validates structured execution plans via local Ollama."""

    def __init__(self, ollama_client: OllamaClient) -> None:
        self._ollama_client = ollama_client

    def _build_system_prompt(self) -> str:
        tools_text = format_tools_for_prompt()
        return (
            "You are a local-first AI task planner. Do NOT execute anything or claim approval.\n"
            "Break the user's instruction into a safe, ordered plan using ONLY these registered tools "
            "(or null tool_name for pure reasoning steps):\n"
            f"{tools_text}\n\n"
            "Return ONLY valid JSON with this exact structure:\n"
            "{\n"
            '  "objective": "concise goal",\n'
            '  "steps": [\n'
            "    {\n"
            '      "step_number": 1,\n'
            '      "title": "short step title",\n'
            '      "description": "what this step does",\n'
            '      "tool_name": "registered.tool_name or null",\n'
            '      "arguments": {},\n'
            '      "risk_level": "low | medium | high"\n'
            "    }\n"
            "  ],\n"
            '  "required_tools": [\n'
            "    {\n"
            '      "tool_name": "registered.tool_name",\n'
            '      "purpose": "why this tool is needed",\n'
            '      "risk_level": "low | medium | high",\n'
            '      "required_arguments": {}\n'
            "    }\n"
            "  ],\n"
            '  "missing_information": ["missing detail if any"],\n'
            '  "clarification_questions": ["question for the user if needed"],\n'
            '  "risk_classification": "low | medium | high"\n'
            "}\n"
            "Rules:\n"
            "- Only use enabled tools for executable steps.\n"
            "- Always populate step.arguments with the exact parameters needed (for example: "
            '{"path": "..."} for workspace.list_dir/workspace.read_file, '
            '{"url": "https://..."} for web.fetch_page, '
            '{"title": "...", "body": "..."} for notes.save_summary). Do not leave arguments empty when the user specified them.\n'
            "- Never invent unregistered tool names.\n"
            "- If critical details are missing or ambiguous, list them in missing_information and clarification_questions.\n"
            "- Never include approval fields or assume permission."
        )

    async def generate_plan(self, instruction: str) -> GeneratedPlanDraft:
        """Ask local Ollama to plan the instruction and validate strictly via Pydantic."""
        messages = [
            {"role": "system", "content": self._build_system_prompt()},
            {"role": "user", "content": instruction},
        ]
        result = await self._ollama_client.chat_messages(
            messages,
            response_format="json",
        )

        raw_obj = _extract_json_payload(result.content)
        if not isinstance(raw_obj, dict):
            raise PlannerValidationError("Plan JSON root must be an object.")

        try:
            draft = _ModelPlanDraft.model_validate(raw_obj)
        except ValidationError as exc:
            logger.warning("Planner rejected malformed model output", extra={"errors": len(exc.errors())})
            raise PlannerValidationError("Model plan failed schema validation.") from exc

        objective = draft.objective.strip()
        if not objective:
            raise PlannerValidationError("Plan objective cannot be empty.")

        missing_info = [item.strip() for item in draft.missing_information if item.strip()]
        questions = [item.strip() for item in draft.clarification_questions if item.strip()]
        needs_review = bool(missing_info or questions)

        if not draft.steps and not needs_review:
            raise PlannerValidationError(
                "Plan must contain at least one ordered step or clarification questions."
            )

        validated_steps: list[PlanStep] = []
        highest_risk: RiskLevel = draft.risk_classification
        inferred_tools: dict[str, ToolRequirement] = {}

        required_args_by_tool = {
            req.tool_name: req.required_arguments
            for req in draft.required_tools
            if req.required_arguments
        }

        sorted_steps = sorted(draft.steps, key=lambda item: item.step_number)
        for index, step in enumerate(sorted_steps, start=1):
            tool_name = step.tool_name.strip() if isinstance(step.tool_name, str) and step.tool_name.strip() else None
            step_risk: RiskLevel = step.risk_level
            step_args = step.arguments or (
                dict(required_args_by_tool[tool_name])
                if tool_name is not None and tool_name in required_args_by_tool
                else {}
            )

            if tool_name is not None:
                reg_tool = get_registered_tool(tool_name)
                if reg_tool is None:
                    raise PlannerValidationError(
                        f"Plan referenced unregistered tool '{tool_name}'."
                    )
                step_risk = _max_risk(step_risk, reg_tool.risk_level)
                inferred_tools.setdefault(
                    tool_name,
                    ToolRequirement(
                        tool_name=tool_name,
                        purpose=step.title.strip(),
                        risk_level=reg_tool.risk_level,
                        required_arguments=step_args,
                    ),
                )

            highest_risk = _max_risk(highest_risk, step_risk)
            validated_steps.append(
                PlanStep(
                    step_number=index,
                    title=step.title.strip(),
                    description=step.description.strip(),
                    tool_name=tool_name,
                    arguments=step_args,
                    risk_level=step_risk,
                )
            )

        validated_tools: list[ToolRequirement] = []
        seen_tools: set[str] = set()
        for tool_req in draft.required_tools:
            reg_tool = get_registered_tool(tool_req.tool_name)
            if reg_tool is None:
                raise PlannerValidationError(
                    f"Required tool '{tool_req.tool_name}' is not registered."
                )
            effective_risk = _max_risk(tool_req.risk_level, reg_tool.risk_level)
            highest_risk = _max_risk(highest_risk, effective_risk)
            seen_tools.add(tool_req.tool_name)
            validated_tools.append(
                ToolRequirement(
                    tool_name=tool_req.tool_name,
                    purpose=tool_req.purpose.strip(),
                    risk_level=effective_risk,
                    required_arguments=tool_req.required_arguments,
                )
            )

        for tool_name, fallback_req in inferred_tools.items():
            if tool_name not in seen_tools:
                validated_tools.append(fallback_req)

        return GeneratedPlanDraft(
            objective=objective,
            steps=validated_steps,
            required_tools=validated_tools,
            missing_information=missing_info,
            clarification_questions=questions,
            risk_classification=highest_risk,
            needs_review=needs_review,
            model_name=result.model,
        )
