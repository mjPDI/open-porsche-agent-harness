"""
Agent Runloop — invocation loop for a single event.

The agent keeps calling tools until it produces a final text response
(or hits the hard invocation limit). Returns a RunResult so callers
can inspect whether the agent finished cleanly or was interrupted.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from enum import StrEnum, auto
from typing import Any, cast

import litellm
from litellm import ModelResponse

from .config import ApprovalConfig
from .events import Event
from .prompts import SYSTEM_PROMPTS, format_event_as_system_instruction
from .tools import execute_system_tool_call, get_litellm_tools

DEFAULT_MODEL = "claude-sonnet-4.6"

# ---------------------------------------------------------------------------
# Invocation limits
# ---------------------------------------------------------------------------

SOFT_INVOCATION_LIMIT = 20  # inject "wrap up" prompt at this step
HARD_INVOCATION_LIMIT = 25  # kill switch — stop no matter what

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
    AWAITING_APPROVAL = auto()  # tool calls require approval before execution


@dataclass
class RunResult:
    """Returned by run_event so callers can react to how the agent finished."""

    status: RunStatus
    content: str
    event: Event
    steps_taken: int
    pending_tool_calls: list[dict[str, Any]] = field(default_factory=list)
    notify_actions: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Approval helpers
# ---------------------------------------------------------------------------


def _get_approval_level(tool_name: str, approval_config: ApprovalConfig | None) -> str:
    """Return the approval level for a tool call: 'none', 'notify', or 'require'."""
    if approval_config is None:
        return "none"
    return approval_config.actions.get(tool_name, approval_config.default)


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
) -> RunResult:
    """Process a single event through the full invocation loop.

    The agent keeps calling tools until it produces a final text response
    (or hits the hard invocation limit). Returns a RunResult so callers
    can inspect whether the agent finished cleanly or was interrupted.
    """
    system_prompt = SYSTEM_PROMPTS[event.type]
    user_content = format_event_as_system_instruction(event)

    # Append the incoming event to thread history
    thread.history.append({"role": "user", "content": user_content})

    tools = get_litellm_tools()

    soft_limit_injected = False
    notify_actions: list[str] = []

    # --- Invocation loop ---
    for step in range(HARD_INVOCATION_LIMIT):
        # At the soft limit, nudge the agent to wrap up
        if step >= SOFT_INVOCATION_LIMIT and not soft_limit_injected:
            thread.history.append({"role": "user", "content": WRAP_UP_PROMPT})
            soft_limit_injected = True

        messages = [
            {"role": "system", "content": system_prompt},
            *thread.history,
        ]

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

        response = cast(ModelResponse, await litellm.acompletion(**kwargs))
        choice = response.choices[0]
        assistant_msg = choice.message

        # Append the raw assistant message (may contain tool_calls)
        msg_dict: dict[str, Any] = {
            "role": "assistant",
            "content": assistant_msg.content or "",
        }
        if assistant_msg.tool_calls:
            msg_dict["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in assistant_msg.tool_calls
            ]
        thread.history.append(msg_dict)

        # If no tool calls, the agent is done — return final response
        if not assistant_msg.tool_calls:
            return RunResult(
                status=RunStatus.COMPLETED,
                content=assistant_msg.content or "",
                event=event,
                steps_taken=step + 1,
                notify_actions=notify_actions,
            )

        # Check approval levels for all tool calls
        if approval_config:
            levels = [
                _get_approval_level(tc.function.name, approval_config)
                for tc in assistant_msg.tool_calls
            ]
            if "require" in levels:
                # Hold the entire batch — don't execute any
                pending = [
                    {
                        "id": tc.id,
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    }
                    for tc in assistant_msg.tool_calls
                ]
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
                    "id": tc.id,
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                }
                for tc in assistant_msg.tool_calls
            ]
            cap_msg = (
                f"[system] Hard invocation limit reached ({HARD_INVOCATION_LIMIT} steps). "
                f"{len(pending)} tool call(s) were not executed."
            )
            thread.history.append({"role": "user", "content": cap_msg})
            return RunResult(
                status=RunStatus.INTERRUPTED,
                content=cap_msg,
                event=event,
                steps_taken=step + 1,
                pending_tool_calls=pending,
            )

        # Execute all tool calls and append results to history
        tool_results = await asyncio.gather(
            *[execute_system_tool_call(tc) for tc in assistant_msg.tool_calls]
        )
        for tool_msg in tool_results:
            thread.history.append(tool_msg)

        # Collect notify-level tool names for caller awareness
        if approval_config:
            for tc in assistant_msg.tool_calls:
                if _get_approval_level(tc.function.name, approval_config) == "notify":
                    notify_actions.append(tc.function.name)

    # Shouldn't reach here, but just in case
    return RunResult(
        status=RunStatus.INTERRUPTED,
        content="[system] Invocation loop exited unexpectedly.",
        event=event,
        steps_taken=HARD_INVOCATION_LIMIT,
    )
