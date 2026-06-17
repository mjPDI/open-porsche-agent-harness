"""
Stream accumulator — reassembles litellm streaming chunks into a complete message.

Handles:
- Content text deltas (emitted to callback as they arrive)
- Tool call deltas (accumulated by index, assembled at end)
- The copilot-api quirk where tool_calls may arrive in later choices

Designed to be testable independently of the full runloop.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import structlog

logger = structlog.get_logger()


@dataclass
class AccumulatedMessage:
    """The fully assembled message after stream consumption."""

    content: str
    tool_calls: list[dict[str, Any]] | None = None
    finish_reason: str | None = None


@dataclass
class _ToolCallAccumulator:
    """Buffers partial tool_call deltas by index."""

    id: str = ""
    name: str = ""
    arguments: str = ""


# Type for the callback that receives content deltas in real-time
DeltaCallback = Callable[[str], Awaitable[None]]


async def accumulate_stream(
    stream: Any,
    *,
    on_content_delta: DeltaCallback | None = None,
    on_tool_start: Callable[[str, str], Awaitable[None]] | None = None,
) -> AccumulatedMessage:
    """Consume a litellm streaming response and return the assembled message.

    Args:
        stream: The async iterator from litellm.acompletion(stream=True).
        on_content_delta: Called with each text chunk as it arrives.
            Signature: async def callback(text: str) -> None
        on_tool_start: Called when a new tool_call is first detected.
            Signature: async def callback(tool_call_id: str, tool_name: str) -> None

    Returns:
        AccumulatedMessage with the full content and assembled tool_calls.
    """
    content_parts: list[str] = []
    tool_accumulators: dict[int, _ToolCallAccumulator] = {}
    finish_reason: str | None = None
    notified_tools: set[int] = set()  # track which tool indices we've notified about

    async for chunk in stream:
        if not chunk.choices:
            continue

        choice = chunk.choices[0]
        delta = choice.delta

        # Track finish_reason from the final chunk
        if choice.finish_reason:
            finish_reason = choice.finish_reason

        # Content deltas
        if hasattr(delta, "content") and delta.content:
            content_parts.append(delta.content)
            if on_content_delta:
                await on_content_delta(delta.content)

        # Tool call deltas
        if hasattr(delta, "tool_calls") and delta.tool_calls:
            for tc_delta in delta.tool_calls:
                idx = tc_delta.index if hasattr(tc_delta, "index") else 0

                if idx not in tool_accumulators:
                    tool_accumulators[idx] = _ToolCallAccumulator()

                acc = tool_accumulators[idx]

                # Accumulate id
                if hasattr(tc_delta, "id") and tc_delta.id:
                    acc.id += tc_delta.id

                # Accumulate function name
                if hasattr(tc_delta, "function") and tc_delta.function:
                    if hasattr(tc_delta.function, "name") and tc_delta.function.name:
                        acc.name += tc_delta.function.name
                    if (
                        hasattr(tc_delta.function, "arguments")
                        and tc_delta.function.arguments
                    ):
                        acc.arguments += tc_delta.function.arguments

                # Notify tool_start once we have enough info
                if idx not in notified_tools and acc.id and acc.name:
                    notified_tools.add(idx)
                    if on_tool_start:
                        await on_tool_start(acc.id, acc.name)

    # Assemble final tool_calls list
    assembled_tool_calls: list[dict[str, Any]] | None = None
    if tool_accumulators:
        assembled_tool_calls = []
        for idx in sorted(tool_accumulators.keys()):
            acc = tool_accumulators[idx]
            assembled_tool_calls.append(
                {
                    "id": acc.id,
                    "type": "function",
                    "function": {
                        "name": acc.name,
                        "arguments": acc.arguments,
                    },
                }
            )

    return AccumulatedMessage(
        content="".join(content_parts),
        tool_calls=assembled_tool_calls,
        finish_reason=finish_reason,
    )
