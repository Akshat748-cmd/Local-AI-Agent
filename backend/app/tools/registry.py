"""Declarative registry of allowed agent tools."""

from dataclasses import dataclass
from typing import Literal

RiskLevel = Literal["low", "medium", "high"]
OperationMode = Literal["read_only", "write"]


@dataclass(frozen=True)
class RegisteredTool:
    """Metadata describing a registered tool available for planning and execution."""

    name: str
    description: str
    risk_level: RiskLevel
    parameters_hint: str
    executable: bool = False
    operation_mode: OperationMode = "read_only"


REGISTERED_TOOLS: dict[str, RegisteredTool] = {
    "web.fetch_page": RegisteredTool(
        name="web.fetch_page",
        description="Fetch and analyze a public HTTP/HTTPS HTML page with SSRF protection.",
        risk_level="medium",
        parameters_hint='{"url": "https://example.com"}',
        executable=True,
        operation_mode="read_only",
    ),
    "workspace.list_dir": RegisteredTool(
        name="workspace.list_dir",
        description="List files and subdirectories inside the scoped workspace.",
        risk_level="low",
        parameters_hint='{"path": "."}',
        executable=True,
        operation_mode="read_only",
    ),
    "workspace.read_file": RegisteredTool(
        name="workspace.read_file",
        description="Read an allowed text file inside the scoped workspace.",
        risk_level="low",
        parameters_hint='{"path": "README.md"}',
        executable=True,
        operation_mode="read_only",
    ),
    "notes.save_summary": RegisteredTool(
        name="notes.save_summary",
        description="Save a new Markdown summary note inside the dedicated workspace notes folder.",
        risk_level="medium",
        parameters_hint='{"title": "Summary Title", "body": "Markdown content"}',
        executable=True,
        operation_mode="write",
    ),
    "workspace.write_file": RegisteredTool(
        name="workspace.write_file",
        description="Create or modify arbitrary workspace files (disabled).",
        risk_level="high",
        parameters_hint='{"path": "relative/file.txt", "content": "..."}',
        executable=False,
        operation_mode="write",
    ),
    "system.run_command": RegisteredTool(
        name="system.run_command",
        description="Run a scoped local command (disabled).",
        risk_level="high",
        parameters_hint='{"command": "..."}',
        executable=False,
        operation_mode="write",
    ),
}


def is_registered_tool(name: str) -> bool:
    """Return True if the tool name exists in the declarative registry."""
    return name in REGISTERED_TOOLS


def get_registered_tool(name: str) -> RegisteredTool | None:
    """Lookup tool metadata by exact registered name."""
    return REGISTERED_TOOLS.get(name)


def format_tools_for_prompt() -> str:
    """Format registered tool descriptions for the planner system prompt."""
    lines = []
    for tool in REGISTERED_TOOLS.values():
        status_note = "enabled" if tool.executable else "disabled"
        lines.append(
            f"- {tool.name} (risk: {tool.risk_level}, mode: {tool.operation_mode}, {status_note}): "
            f"{tool.description} Args example: {tool.parameters_hint}"
        )
    return "\n".join(lines)
