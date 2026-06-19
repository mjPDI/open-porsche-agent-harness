"""
Agent Runloop — invocation loop for a single event.

The agent keeps calling tools until it produces a final text response
(or hits the hard invocation limit). Returns a RunResult so callers
can inspect whether the agent finished cleanly or was interrupted.

Supports two modes:
- **Streaming** (default): Uses litellm streaming to emit content deltas
  to the thread's event bus in real-time via the stream accumulator.
- **Non-streaming** (fallback for tests/direct API): Waits for the full
  response and emits the complete message at once.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from enum import StrEnum, auto
from typing import Any, cast

import litellm
import structlog
from litellm import ModelResponse

from .config import ApprovalConfig
from .events import Event
from .prompts import SYSTEM_PROMPTS, format_event_as_system_instruction
from .stream_accumulator import AccumulatedMessage, accumulate_stream
from .tools import _tool_result, execute_system_tool_call, get_litellm_tools

logger = structlog.get_logger()

DEFAULT_MODEL = "claude-sonnet-4.6"

# ---------------------------------------------------------------------------
# Invocation limits
# ---------------------------------------------------------------------------

# Two-tier limit: soft injects a "wrap up" nudge so the agent finishes
# gracefully; hard is an unconditional kill switch that drops pending
# tool calls and returns INTERRUPTED.
SOFT_INVOCATION_LIMIT = 20
HARD_INVOCATION_LIMIT = 25

WRAP_UP_PROMPT = (
    "[system] You are approaching the invocation limit. "
    "Finish your current task and provide a final response. "
    "Do not start new tool calls unless absolutely necessary."
)

# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


class RunStatus(StrEnum):
    """Outcome of a single run_event invocation."""

    COMPLETED = auto()  # agent finished cleanly with a text response
    INTERRUPTED = auto()  # hit the hard limit mid-tool-call
    ERROR = auto()  # an exception occurred
    AWAITING_APPROVAL = auto()  # pauses the drain queue until approval resolves


@dataclass
class RunResult:
    """Returned by run_event so callers can react to how the agent finished."""

    status: RunStatus
    content: str
    event: Event
    steps_taken: int
    #: Non-empty for INTERRUPTED (hit hard limit) and AWAITING_APPROVAL
    #: (tool calls that need user consent before execution).
    pending_tool_calls: list[dict[str, Any]] = field(default_factory=list)
    notify_actions: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Approval helpers
# ---------------------------------------------------------------------------


def _get_approval_level(tool_name: str, approval_config: ApprovalConfig | None) -> str:
    """Return the approval level for a tool call: 'none', 'notify', or 'require'.

    Falls back to approval_config.default when the tool has no explicit entry.
    """
    if approval_config is None:
        return "none"
    return approval_config.actions.get(tool_name, approval_config.default)


# ---------------------------------------------------------------------------
# Response normalization (non-streaming fallback)
# ---------------------------------------------------------------------------


def _merge_choices(response: ModelResponse) -> None:
    """Merge multi-choice responses into a single canonical choice.

    Some API proxies (e.g. copilot-api) translate Anthropic responses into
    multiple OpenAI ``choices`` — one for text content and another for
    tool_calls.  The standard OpenAI and Anthropic APIs always return a
    single choice with both fields together, so litellm only inspects
    ``choices[0]``.

    This function detects the split pattern and merges tool_calls from
    later choices into the first, so the rest of the runloop doesn't
    need to care about the upstream response shape.
    """
    if len(response.choices) <= 1:
        return

    first = response.choices[0]
    if first.message.tool_calls:
        return  # already has tool_calls, nothing to merge

    for extra in response.choices[1:]:
        if extra.message.tool_calls:
            logger.info(
                "merging_split_choices",
                source_choice=response.choices.index(extra),
                tool_call_count=len(extra.message.tool_calls),
                tool_call_names=[tc.function.name for tc in extra.message.tool_calls],
            )
            first.message.tool_calls = extra.message.tool_calls
            if hasattr(extra, "finish_reason"):
                first.finish_reason = extra.finish_reason
            break


# ---------------------------------------------------------------------------
# Tool-call routing
# ---------------------------------------------------------------------------


async def _execute_tool_call(
    tool_call: Any,
    mcp_registry: Any = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Route a tool call to either a static handler or an MCP server.

    Tool names containing ``__`` are MCP tools (format: ``server__tool``).
    All others are static tools from the local registry.
    The optional context dict is forwarded to static tool handlers that need
    runtime state (store, thread_id).
    """
    name = tool_call.function.name

    if "__" in name and mcp_registry is not None:
        # MCP tool — route to the appropriate server
        raw_args = tool_call.function.arguments
        try:
            arguments = json.loads(raw_args) if raw_args else {}
        except json.JSONDecodeError:
            return _tool_result(
                tool_call.id, f"Error: could not parse arguments: {raw_args}"
            )

        try:
            result = await mcp_registry.call_tool(name, arguments)
            return _tool_result(tool_call.id, result)
        except Exception as exc:
            return _tool_result(
                tool_call.id, f"Error executing MCP tool '{name}': {exc}"
            )
    else:
        # Static tool — use existing handler
        return await execute_system_tool_call(tool_call, context=context)


# ---------------------------------------------------------------------------
# LLM call helpers (streaming + non-streaming)
# ---------------------------------------------------------------------------


@dataclass
class _ToolCallProxy:
    """Lightweight proxy matching the interface _execute_tool_call expects."""

    id: str
    function: Any


@dataclass
class _FunctionProxy:
    """Proxy for tool_call.function with .name and .arguments attrs."""

    name: str
    arguments: str


async def _call_llm_streaming(
    kwargs: dict[str, Any],
    thread: Any,
) -> AccumulatedMessage:
    """Call the LLM in streaming mode and emit deltas to the thread's event bus.

    Returns the fully accumulated message after the stream ends.
    """

    async def _on_content_delta(text: str) -> None:
        await thread.emit("assistant_delta", {"content": text})

    async def _on_tool_start(tool_id: str, tool_name: str) -> None:
        await thread.emit("tool_start", {"id": tool_id, "name": tool_name})

    kwargs["stream"] = True
    stream = await litellm.acompletion(**kwargs)

    return await accumulate_stream(
        stream,
        on_content_delta=_on_content_delta,
        on_tool_start=_on_tool_start,
    )


async def _call_llm_non_streaming(
    kwargs: dict[str, Any],
) -> AccumulatedMessage:
    """Call the LLM without streaming. Used as fallback (tests, direct API).

    Applies _merge_choices to handle the copilot-api multi-choice quirk.
    """
    response = cast(ModelResponse, await litellm.acompletion(**kwargs))
    _merge_choices(response)
    choice = response.choices[0]
    msg = choice.message

    tool_calls = None
    if msg.tool_calls:
        tool_calls = [
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            }
            for tc in msg.tool_calls
        ]

    return AccumulatedMessage(
        content=msg.content or "",
        tool_calls=tool_calls,
        finish_reason=getattr(choice, "finish_reason", None),
    )


# ---------------------------------------------------------------------------
# Invocation loop
# ---------------------------------------------------------------------------


async def run_event(
    thread: Any,  # Thread from thread.py — use Any to avoid circular import
    event: Event,
    *,
    model: str = DEFAULT_MODEL,
    api_base: str | None = None,
    approval_config: Any = None,  # ApprovalConfig from config.py
    mcp_registry: Any = None,  # MCPRegistry from mcp_registry.py
    system_prompt_override: str | None = None,  # Skill prompt from skills.py
    pre_user_content: str | None = None,  # Stage directive injected before user msg
    store: Any = None,  # MessageStore — passed through to tool handlers
    skill_loader: Any = None,  # SkillLoader — passed through to tool handlers
    stream: bool = True,  # Use streaming mode (emit deltas to event bus)
) -> RunResult:
    """Process a single event through the full invocation loop.

    Pattern: send full history to the LLM → if the response contains tool
    calls, execute them and loop; if it's a plain text response, return.
    Repeats up to HARD_INVOCATION_LIMIT times.

    Mutates ``thread.history`` directly and also persists to SQLite via
    ``thread.add_message`` / ``thread._store``.

    If *system_prompt_override* is provided (e.g. from a skill's SKILL.md),
    it replaces the default event-type prompt.  If *pre_user_content* is
    provided (e.g. a stage directive), it is injected as a user message
    before the event content.

    When *stream* is True (default), content deltas are emitted to the
    thread's event bus in real-time as they arrive from the LLM.
    """
    from datetime import datetime, timezone

    base_prompt = system_prompt_override or SYSTEM_PROMPTS[event.type]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    system_prompt = f"Current date: {today} (UTC)\n\n{base_prompt}"
    user_content = format_event_as_system_instruction(event)

    # pre_user_content is injected ephemerally — not persisted or emitted to SSE
    ephemeral_prefix = pre_user_content

    # The actual user message IS persisted and carries context_ids metadata
    context_ids = event.data.get("context_ids") if event.data else None
    await thread.add_message(
        "user",
        user_content,
        event_type=event.type.value,
        event_id=event.id,
        context_ids=context_ids,
    )

    # Build merged tool list: static tools + MCP tools for this thread
    static_tools = get_litellm_tools() or []
    mcp_tools = []
    if mcp_registry and thread.mcp_servers:
        mcp_tools = mcp_registry.get_tools_for_thread(thread.mcp_servers)
    tools = (static_tools + mcp_tools) or None

    soft_limit_injected = False
    notify_actions: list[str] = []

    # Determine if streaming is possible (need emit support on thread)
    use_streaming = stream and hasattr(thread, "emit")

    # --- Invocation loop ---
    logger.info(
        "runloop_start",
        thread_id=thread.id,
        event_id=event.id,
        tool_count=len(tools) if tools else 0,
        streaming=use_streaming,
    )

    # Emit status to SSE subscribers
    if use_streaming:
        await thread.emit("status", {"state": "thinking"})

    for step in range(HARD_INVOCATION_LIMIT):
        # At the soft limit, nudge the agent to wrap up
        if step >= SOFT_INVOCATION_LIMIT and not soft_limit_injected:
            await thread.add_message("user", WRAP_UP_PROMPT)
            soft_limit_injected = True

        messages = [
            {"role": "system", "content": system_prompt},
            *thread.history,
        ]
        # Inject ephemeral pre_user_content only on the first step.
        # On subsequent iterations (tool-call loops), the prefix was already
        # seen by the LLM and re-injecting it can break the required
        # assistant(tool_calls) → tool_result message ordering.
        if ephemeral_prefix and step == 0:
            # Find the last user message index to insert before it
            insert_idx = len(messages) - 1
            for i in range(len(messages) - 1, -1, -1):
                if messages[i].get("role") == "user":
                    insert_idx = i
                    break
            messages.insert(insert_idx, {"role": "user", "content": ephemeral_prefix})

        kwargs: dict[str, Any] = {"model": model, "messages": messages}
        if api_base:
            kwargs["api_base"] = api_base
            kwargs["api_key"] = "copilot"  # placeholder — copilot-api handles auth
            # Force OpenAI-compatible routing so litellm hits
            # /v1/chat/completions instead of /v1/messages
            if not kwargs["model"].startswith("openai/"):
                kwargs["model"] = f"openai/{kwargs['model']}"
        if tools:
            kwargs["tools"] = tools

        logger.info(
            "runloop_llm_call",
            thread_id=thread.id,
            step=step,
            message_count=len(messages),
            has_tools=tools is not None,
            streaming=use_streaming,
        )

        # Call LLM (streaming or non-streaming)
        if use_streaming:
            accumulated = await _call_llm_streaming(kwargs, thread)
        else:
            accumulated = await _call_llm_non_streaming(kwargs)

        logger.info(
            "runloop_llm_response",
            thread_id=thread.id,
            step=step,
            finish_reason=accumulated.finish_reason,
            has_content=bool(accumulated.content),
            content_preview=accumulated.content[:200] if accumulated.content else "",
            has_tool_calls=accumulated.tool_calls is not None,
            tool_call_count=len(accumulated.tool_calls)
            if accumulated.tool_calls
            else 0,
        )

        # Append the assistant message to history
        msg_dict: dict[str, Any] = {
            "role": "assistant",
            "content": accumulated.content,
        }
        if accumulated.tool_calls:
            msg_dict["tool_calls"] = accumulated.tool_calls
        # In-memory history gets the full dict (including tool_calls) because
        # the LLM needs it on the next turn.  SQLite also persists tool_call
        # metadata (tool_calls, tool_call_id) so reloaded threads send
        # valid history to the LLM.
        thread.history.append(msg_dict)
        if thread._store:
            await thread._store.add_message(
                thread_id=thread.id,
                role="assistant",
                content=accumulated.content,
                tool_calls=json.dumps(accumulated.tool_calls)
                if accumulated.tool_calls
                else None,
            )

        # If no tool calls, the agent is done — return final response
        if not accumulated.tool_calls:
            logger.info(
                "runloop_completed",
                thread_id=thread.id,
                step=step,
                reason="no_tool_calls",
                content_preview=accumulated.content[:200]
                if accumulated.content
                else "",
            )
            # Emit final events to SSE subscribers
            if use_streaming:
                await thread.emit("assistant_done", {})
                await thread.emit("status", {"state": "idle"})
                await thread.emit("done", {})
            return RunResult(
                status=RunStatus.COMPLETED,
                content=accumulated.content,
                event=event,
                steps_taken=step + 1,
                notify_actions=notify_actions,
            )

        # Check approval levels for all tool calls
        if approval_config:
            levels = [
                _get_approval_level(tc["function"]["name"] or "", approval_config)
                for tc in accumulated.tool_calls
            ]
            if "require" in levels:
                # Hold the entire batch — don't execute any
                pending = [
                    {
                        "id": tc["id"],
                        "name": tc["function"]["name"],
                        "arguments": tc["function"]["arguments"],
                    }
                    for tc in accumulated.tool_calls
                ]
                if use_streaming:
                    await thread.emit("status", {"state": "idle"})
                return RunResult(
                    status=RunStatus.AWAITING_APPROVAL,
                    content="Approval required for pending tool calls.",
                    event=event,
                    steps_taken=step + 1,
                    pending_tool_calls=pending,
                )

        # Check if we'd exceed the hard limit by executing these tool calls
        if step + 1 >= HARD_INVOCATION_LIMIT:
            pending = [
                {
                    "id": tc["id"],
                    "name": tc["function"]["name"],
                    "arguments": tc["function"]["arguments"],
                }
                for tc in accumulated.tool_calls
            ]
            cap_msg = (
                f"[system] Hard invocation limit reached ({HARD_INVOCATION_LIMIT} steps). "
                f"{len(pending)} tool call(s) were not executed."
            )
            await thread.add_message("user", cap_msg)
            if use_streaming:
                await thread.emit("status", {"state": "idle"})
                await thread.emit("done", {})
            return RunResult(
                status=RunStatus.INTERRUPTED,
                content=cap_msg,
                event=event,
                steps_taken=step + 1,
                pending_tool_calls=pending,
            )

        # Build tool context for handlers that need store/thread access
        tool_context = {
            "store": store,
            "thread_id": thread.id,
            "thread": thread,
            "skill_loader": skill_loader,
        }

        # Emit tool_calling status
        if use_streaming:
            await thread.emit("status", {"state": "tool_calling"})

        # Execute all tool calls and append results to history
        logger.info(
            "runloop_executing_tools",
            thread_id=thread.id,
            step=step,
            tool_names=[tc["function"]["name"] for tc in accumulated.tool_calls],
        )

        # Build proxy objects for _execute_tool_call (expects .id, .function.name, .function.arguments)
        tool_call_proxies = [
            _ToolCallProxy(
                id=tc["id"],
                function=_FunctionProxy(
                    name=tc["function"]["name"],
                    arguments=tc["function"]["arguments"],
                ),
            )
            for tc in accumulated.tool_calls
        ]

        tool_results = await asyncio.gather(
            *[
                _execute_tool_call(tc, mcp_registry, context=tool_context)
                for tc in tool_call_proxies
            ]
        )
        for i, tool_msg in enumerate(tool_results):
            tc_name = accumulated.tool_calls[i]["function"]["name"]
            success = not tool_msg.get("content", "").startswith("Error")
            logger.info(
                "runloop_tool_result",
                thread_id=thread.id,
                step=step,
                tool_call_id=tool_msg.get("tool_call_id"),
                result_preview=tool_msg.get("content", "")[:200],
            )
            # Emit tool_end to SSE subscribers
            if use_streaming:
                await thread.emit(
                    "tool_end",
                    {
                        "id": accumulated.tool_calls[i]["id"],
                        "name": tc_name,
                        "success": success,
                    },
                )
            thread.history.append(tool_msg)
            if thread._store:
                await thread._store.add_message(
                    thread_id=thread.id,
                    role=tool_msg["role"],
                    content=tool_msg.get("content", ""),
                    tool_call_id=tool_msg.get("tool_call_id"),
                )

        # Collect notify-level tool names for caller awareness
        if approval_config:
            for tc in accumulated.tool_calls:
                name = tc["function"]["name"] or ""
                if _get_approval_level(name, approval_config) == "notify":
                    notify_actions.append(name)

        # Emit thinking status for next iteration
        if use_streaming:
            await thread.emit("status", {"state": "thinking"})

    # Shouldn't reach here, but just in case
    if use_streaming:
        await thread.emit("status", {"state": "idle"})
        await thread.emit("done", {})
    return RunResult(
        status=RunStatus.INTERRUPTED,
        content="[system] Invocation loop exited unexpectedly.",
        event=event,
        steps_taken=HARD_INVOCATION_LIMIT,
    )
