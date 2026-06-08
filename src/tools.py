"""
Tools — static tool definitions and execution.

Static tools are hardcoded into the harness and always available to the agent.
They are defined once and don't change at runtime.

Dynamic, per-thread tooling (add/remove tools per conversation) will be handled
by MCP (Model Context Protocol) servers. When that work lands, the invocation
loop will merge this static tools list with whatever MCP servers are attached
to a given thread. See: https://modelcontextprotocol.io
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

# Sync or async callable that receives parsed kwargs and returns a result string.
ToolHandler = Callable[..., Awaitable[str] | str]


@dataclass
class ToolDefinition:
    """One tool the agent can invoke.

    Registered in STATIC_TOOLS at module load time; use conftest.register_tool in tests.
    """

    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema for the function parameters
    handler: ToolHandler

    def to_litellm_format(self) -> dict[str, Any]:
        """Return this tool in the format litellm / OpenAI expects."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


# ---------------------------------------------------------------------------
# Static tools — add new tools here
# ---------------------------------------------------------------------------

# Populated at import time. Tests use conftest.register_tool to temporarily add tools.
STATIC_TOOLS: list[ToolDefinition] = [
    # Example:
    # ToolDefinition(
    #     name="get_current_time",
    #     description="Returns the current UTC time.",
    #     parameters={"type": "object", "properties": {}},
    #     handler=lambda: datetime.now(timezone.utc).isoformat(),
    # ),
]


def get_litellm_tools() -> list[dict[str, Any]] | None:
    """Return all static tools in litellm format, or None if there are none."""
    if not STATIC_TOOLS:
        return None
    return [t.to_litellm_format() for t in STATIC_TOOLS]


def get_tool(name: str) -> ToolDefinition | None:
    """Look up a static tool by name."""
    for t in STATIC_TOOLS:
        if t.name == name:
            return t
    return None


# ---------------------------------------------------------------------------
# Tool execution
# ---------------------------------------------------------------------------


def _tool_result(tool_call_id: str, content: str) -> dict[str, Any]:
    """Build a tool result message matching the OpenAI tool result format expected by litellm."""
    return {
        "role": "tool",
        "tool_call_id": tool_call_id,
        "content": content,
    }


async def execute_system_tool_call(
    tool_call: Any,
) -> dict[str, Any]:
    """Run a single static/system-level tool call and return the message for the LLM.

    Handles both sync and async handlers transparently via iscoroutine check.
    """
    name = tool_call.function.name
    raw_args = tool_call.function.arguments

    try:
        args = json.loads(raw_args) if raw_args else {}
    except json.JSONDecodeError:
        return _tool_result(
            tool_call.id, f"Error: could not parse arguments: {raw_args}"
        )

    tool_def = get_tool(name)
    if tool_def is None:
        return _tool_result(tool_call.id, f"Error: unknown tool '{name}'")

    try:
        result = tool_def.handler(**args)
        if asyncio.iscoroutine(result):
            result = await result
    except Exception as exc:
        result = f"Error executing tool '{name}': {exc}"

    return _tool_result(tool_call.id, str(result))
