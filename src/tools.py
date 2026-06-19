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

    Tools that need access to runtime state (store, thread_id) should set
    needs_context=True. The invocation loop will inject a _context dict
    containing {'store': MessageStore, 'thread_id': str} as a kwarg.
    """

    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema for the function parameters
    handler: ToolHandler
    needs_context: bool = False  # When True, handler receives _context kwarg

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

# ---------------------------------------------------------------------------
# Built-in tool handlers — search and attach context
# ---------------------------------------------------------------------------


async def _search_context_handler(
    *,
    _context: dict[str, Any] | None = None,
    query: str | None = None,
    kind: str | None = None,
    group: str | None = None,
    created_after: str | None = None,
    created_before: str | None = None,
    limit: int = 10,
) -> str:
    """Handle search_context tool calls from the LLM.

    Searches the context catalog using FTS5 full-text search and structured
    filters. The group parameter accepts a group name (not ID) — we look up
    the ID from the groups table.
    """
    if _context is None:
        return json.dumps({"error": "Context store not available"})

    store = _context["store"]

    # Resolve group name to group_id if provided
    group_id = None
    if group:
        groups = await store.list_context_groups()
        for g in groups:
            if g.get("id") and g["name"].lower() == group.lower():
                group_id = g["id"]
                break

    results, total = await store.search_context_items(
        query=query,
        kind=kind,
        group_id=group_id,
        created_after=created_after,
        created_before=created_before,
        limit=limit,
    )
    return json.dumps({"results": results, "total": total})


async def _attach_context_handler(
    *,
    _context: dict[str, Any] | None = None,
    context_ids: list[str],
    replace: bool = False,
) -> str:
    """Handle attach_context tool calls from the LLM.

    Attaches context items to the current thread. When replace=False (default),
    merges with existing attachments. When replace=True, replaces all attachments.
    """
    if _context is None:
        return json.dumps({"error": "Context store not available"})

    store = _context["store"]
    thread_id = _context["thread_id"]

    # Merge with existing unless replace=True
    if not replace:
        existing = await store.get_thread_context(thread_id)
        existing_ids = [item["id"] for item in existing]
        context_ids = list(
            dict.fromkeys(existing_ids + context_ids)
        )  # preserve order, dedupe

    attached = await store.set_thread_context(thread_id, context_ids)
    return json.dumps(
        {
            "thread_id": thread_id,
            "attached": attached,
            "total_attached": len(attached),
        }
    )


async def _update_workflow_handler(
    *,
    _context: dict[str, Any] | None = None,
    status: str = "completed",
    summary: str | None = None,
) -> str:
    """Handle update_workflow tool calls from the LLM.

    DEPRECATED: The harness now auto-advances system nodes when the agent
    runloop completes (_drain_queue in thread.py). This handler is kept
    for backward compatibility but is no longer registered in STATIC_TOOLS.
    The agent no longer needs to call this tool — the harness detects
    runloop completion and calls mark_node_complete() directly.
    """
    if _context is None:
        return json.dumps({"error": "Context not available"})

    thread = _context.get("thread")
    if thread is None:
        return json.dumps({"error": "Thread not available"})

    if status != "completed":
        return json.dumps({"error": "Only status='completed' is supported"})

    # Import here to avoid circular imports
    from .skills import mark_node_complete

    skill_loader = _context.get("skill_loader")
    if skill_loader is None:
        return json.dumps({"error": "Skill loader not available"})

    result = await mark_node_complete(thread, skill_loader, summary=summary)
    return json.dumps(result)


# Populated at import time. Tests use conftest.register_tool to temporarily add tools.
STATIC_TOOLS: list[ToolDefinition] = [
    ToolDefinition(
        name="search_context",
        description=(
            "Search the context catalog for relevant items. Use structured filters "
            "(kind, group, date range) for reliable results. Use the query parameter "
            "for keyword search across labels and content. Returns summaries with "
            "snippets — use attach_context to attach relevant items to the current thread."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Full-text search query across item labels and content.",
                },
                "kind": {
                    "type": "string",
                    "enum": [
                        "transcript",
                        "jira_ticket",
                        "confluence_page",
                        "text",
                        "skill_output",
                    ],
                    "description": "Filter by item kind.",
                },
                "group": {
                    "type": "string",
                    "description": "Filter by group name (exact match, case-insensitive).",
                },
                "created_after": {
                    "type": "string",
                    "description": "ISO 8601 date. Only return items created on or after this date.",
                },
                "created_before": {
                    "type": "string",
                    "description": "ISO 8601 date. Only return items created before this date.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum results. Default 10.",
                    "default": 10,
                },
            },
        },
        handler=_search_context_handler,
        needs_context=True,
    ),
    ToolDefinition(
        name="attach_context",
        description=(
            "Attach context items to the current thread. Attached items are included "
            "in the LLM prompt for subsequent messages. Use search_context first to "
            "find relevant item IDs."
        ),
        parameters={
            "type": "object",
            "properties": {
                "context_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of context item IDs to attach.",
                },
                "replace": {
                    "type": "boolean",
                    "description": "If true, replaces all existing attachments. If false (default), adds to existing.",
                    "default": False,
                },
            },
            "required": ["context_ids"],
        },
        handler=_attach_context_handler,
        needs_context=True,
    ),
    # NOTE: update_workflow was removed from the active tool list.
    # The harness now auto-advances system nodes when the agent runloop
    # completes — see _drain_queue in thread.py. The handler and definition
    # are kept in _update_workflow_handler above for backward compatibility
    # and testing, but are no longer exposed to the LLM.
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
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run a single static/system-level tool call and return the message for the LLM.

    Handles both sync and async handlers transparently via iscoroutine check.
    If the tool has needs_context=True, injects the context dict as _context kwarg.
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

    # Inject runtime context for tools that declare they need it
    if tool_def.needs_context and context:
        args["_context"] = context

    try:
        result = tool_def.handler(**args)
        if asyncio.iscoroutine(result):
            result = await result
    except Exception as exc:
        result = f"Error executing tool '{name}': {exc}"

    return _tool_result(tool_call.id, str(result))
