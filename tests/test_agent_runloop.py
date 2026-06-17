from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from conftest import FakeFunction, FakeToolCall

from src.agent_runloop import (
    HARD_INVOCATION_LIMIT,
    SOFT_INVOCATION_LIMIT,
    WRAP_UP_PROMPT,
    RunResult,
    RunStatus,
    _execute_tool_call,
    _merge_choices,
    run_event,
)
from src.events import CronResultEvent, ErrorEvent, MessageEvent

# --- Minimal Thread stub ---


@dataclass
class FakeThread:
    id: str = "test-thread"
    history: list[dict[str, Any]] = field(default_factory=list)
    _store: Any = None

    async def add_message(
        self,
        role: str,
        content: str,
        event_type: str | None = None,
        event_id: str | None = None,
        context_ids: list[str] | None = None,
    ) -> None:
        self.history.append({"role": role, "content": content})


# --- Helpers to build mock LLM responses ---


@dataclass
class FakeMessage:
    content: str | None
    tool_calls: list[FakeToolCall] | None = None


@dataclass
class FakeChoice:
    message: FakeMessage
    finish_reason: str = "stop"


@dataclass
class FakeResponse:
    choices: list[FakeChoice]


def make_text_response(text: str) -> FakeResponse:
    return FakeResponse(
        choices=[FakeChoice(message=FakeMessage(content=text, tool_calls=None))]
    )


def make_tool_response(
    tool_calls: list[FakeToolCall], content: str | None = None
) -> FakeResponse:
    return FakeResponse(
        choices=[
            FakeChoice(message=FakeMessage(content=content, tool_calls=tool_calls))
        ]
    )


# --- Tests ---


class TestRunEventSimpleCompletion:
    @patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock)
    async def test_message_event_completes(self, mock_llm):
        mock_llm.return_value = make_text_response("Hello back!")
        thread = FakeThread()
        event = MessageEvent("Hi")
        result = await run_event(thread, event)
        assert result.status == RunStatus.COMPLETED
        assert result.content == "Hello back!"
        assert result.steps_taken == 1
        assert result.pending_tool_calls == []

    @patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock)
    async def test_history_updated(self, mock_llm):
        mock_llm.return_value = make_text_response("response")
        thread = FakeThread()
        event = MessageEvent("hello")
        await run_event(thread, event)
        assert len(thread.history) == 2  # user + assistant
        assert thread.history[0]["role"] == "user"
        assert thread.history[1]["role"] == "assistant"
        assert thread.history[1]["content"] == "response"

    @patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock)
    async def test_cron_event_completes(self, mock_llm):
        mock_llm.return_value = make_text_response("Job looks good.")
        thread = FakeThread()
        event = CronResultEvent("backup", "success", "done")
        result = await run_event(thread, event)
        assert result.status == RunStatus.COMPLETED


class TestRunEventWithTools:
    @patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock)
    async def test_tool_call_then_completion(self, mock_llm, register_tool):
        # First call: agent wants to call a tool
        # Second call: agent responds with text
        tc = FakeToolCall(
            id="tc-1", function=FakeFunction(name="echo", arguments='{"msg": "hi"}')
        )
        mock_llm.side_effect = [
            make_tool_response([tc]),
            make_text_response("Done!"),
        ]

        register_tool("echo", lambda msg: msg, description="echo", parameters={})

        thread = FakeThread()
        event = MessageEvent("test")
        result = await run_event(thread, event)
        assert result.status == RunStatus.COMPLETED
        assert result.content == "Done!"
        assert result.steps_taken == 2

    @patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock)
    async def test_multiple_tool_calls(self, mock_llm, register_tool):
        tc1 = FakeToolCall(
            id="tc-1", function=FakeFunction(name="echo", arguments='{"msg": "a"}')
        )
        tc2 = FakeToolCall(
            id="tc-2", function=FakeFunction(name="echo", arguments='{"msg": "b"}')
        )
        mock_llm.side_effect = [
            make_tool_response([tc1, tc2]),
            make_text_response("All done"),
        ]

        register_tool("echo", lambda msg: msg, description="echo", parameters={})

        thread = FakeThread()
        result = await run_event(thread, MessageEvent("go"))
        assert result.status == RunStatus.COMPLETED
        # History: user, assistant(tool_calls), tool, tool, assistant(text)
        tool_msgs = [m for m in thread.history if m["role"] == "tool"]
        assert len(tool_msgs) == 2


class TestMultiChoiceMerge:
    """copilot-api splits content and tool_calls across multiple choices.

    The runloop must merge tool_calls from later choices into choices[0].
    """

    @patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock)
    async def test_tool_calls_in_second_choice_are_merged(
        self, mock_llm, register_tool
    ):
        """When choices[0] has content but no tool_calls, and choices[1] has
        tool_calls, the runloop should merge them and execute the tools."""
        tc = FakeToolCall(
            id="tc-merge",
            function=FakeFunction(name="echo", arguments='{"msg": "merged"}'),
        )
        # Simulate copilot-api's multi-choice response:
        # choices[0] = text content only, choices[1] = tool_calls only
        split_response = FakeResponse(
            choices=[
                FakeChoice(
                    message=FakeMessage(
                        content="Let me search for that!", tool_calls=None
                    )
                ),
                FakeChoice(message=FakeMessage(content=None, tool_calls=[tc])),
            ]
        )
        mock_llm.side_effect = [
            split_response,
            make_text_response("Found the results!"),
        ]

        register_tool("echo", lambda msg: msg, description="echo", parameters={})

        thread = FakeThread()
        result = await run_event(thread, MessageEvent("search"))
        assert result.status == RunStatus.COMPLETED
        assert result.content == "Found the results!"
        assert result.steps_taken == 2
        # The tool was actually executed
        tool_msgs = [m for m in thread.history if m["role"] == "tool"]
        assert len(tool_msgs) == 1

    @patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock)
    async def test_single_choice_unaffected(self, mock_llm):
        """Normal single-choice responses still work as before."""
        mock_llm.return_value = make_text_response("Normal reply")
        thread = FakeThread()
        result = await run_event(thread, MessageEvent("hello"))
        assert result.status == RunStatus.COMPLETED
        assert result.content == "Normal reply"
        assert result.steps_taken == 1

    @patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock)
    async def test_single_choice_with_tool_calls_unaffected(
        self, mock_llm, register_tool
    ):
        """Standard single-choice tool call responses work as before."""
        tc = FakeToolCall(
            id="tc-std",
            function=FakeFunction(name="echo", arguments='{"msg": "hi"}'),
        )
        mock_llm.side_effect = [
            make_tool_response([tc]),
            make_text_response("Done"),
        ]
        register_tool("echo", lambda msg: msg, description="echo", parameters={})

        thread = FakeThread()
        result = await run_event(thread, MessageEvent("test"))
        assert result.status == RunStatus.COMPLETED
        assert result.steps_taken == 2


class TestMergeChoicesUnit:
    """Direct unit tests for _merge_choices without running the full runloop."""

    def test_noop_on_single_choice(self):
        resp = FakeResponse(
            choices=[FakeChoice(message=FakeMessage(content="hello", tool_calls=None))]
        )
        _merge_choices(resp)
        assert resp.choices[0].message.tool_calls is None

    def test_noop_when_first_choice_already_has_tool_calls(self):
        tc = FakeToolCall(id="tc-1", function=FakeFunction(name="a", arguments="{}"))
        resp = FakeResponse(
            choices=[
                FakeChoice(message=FakeMessage(content="hi", tool_calls=[tc])),
                FakeChoice(message=FakeMessage(content=None, tool_calls=None)),
            ]
        )
        _merge_choices(resp)
        assert resp.choices[0].message.tool_calls == [tc]

    def test_merges_tool_calls_from_second_choice(self):
        tc = FakeToolCall(id="tc-2", function=FakeFunction(name="b", arguments="{}"))
        resp = FakeResponse(
            choices=[
                FakeChoice(message=FakeMessage(content="thinking...", tool_calls=None)),
                FakeChoice(message=FakeMessage(content=None, tool_calls=[tc])),
            ]
        )
        _merge_choices(resp)
        assert resp.choices[0].message.tool_calls == [tc]

    def test_merges_from_third_choice_if_second_has_none(self):
        tc = FakeToolCall(id="tc-3", function=FakeFunction(name="c", arguments="{}"))
        resp = FakeResponse(
            choices=[
                FakeChoice(message=FakeMessage(content="text", tool_calls=None)),
                FakeChoice(message=FakeMessage(content=None, tool_calls=None)),
                FakeChoice(message=FakeMessage(content=None, tool_calls=[tc])),
            ]
        )
        _merge_choices(resp)
        assert resp.choices[0].message.tool_calls == [tc]


class TestRunEventLimits:
    @patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock)
    async def test_hard_limit_returns_interrupted(self, mock_llm, register_tool):
        tc = FakeToolCall(
            id="tc-1", function=FakeFunction(name="echo", arguments='{"msg": "x"}')
        )
        # Always return tool calls — never finishes
        mock_llm.return_value = make_tool_response([tc])

        register_tool("echo", lambda msg: msg, description="echo", parameters={})

        thread = FakeThread()
        result = await run_event(thread, MessageEvent("go"))
        assert result.status == RunStatus.INTERRUPTED
        assert result.steps_taken == HARD_INVOCATION_LIMIT
        assert len(result.pending_tool_calls) == 1

    @patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock)
    async def test_soft_limit_injects_wrap_up(self, mock_llm, register_tool):
        tc = FakeToolCall(
            id="tc-1", function=FakeFunction(name="echo", arguments='{"msg": "x"}')
        )
        # Return tool calls until soft limit, then text
        responses = []
        for i in range(SOFT_INVOCATION_LIMIT + 1):
            if i == SOFT_INVOCATION_LIMIT:
                responses.append(make_text_response("wrapping up"))
            else:
                responses.append(make_tool_response([tc]))
        mock_llm.side_effect = responses

        register_tool("echo", lambda msg: msg, description="echo", parameters={})

        thread = FakeThread()
        result = await run_event(thread, MessageEvent("go"))
        assert result.status == RunStatus.COMPLETED
        # Check that WRAP_UP_PROMPT was injected into history
        wrap_msgs = [m for m in thread.history if m.get("content") == WRAP_UP_PROMPT]
        assert len(wrap_msgs) == 1


class TestRunEventNoTools:
    @patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock)
    async def test_no_registry(self, mock_llm):
        """Without MCP registry, only static (built-in) tools are sent to litellm."""
        mock_llm.return_value = make_text_response("hi")
        thread = FakeThread()
        result = await run_event(thread, MessageEvent("hello"))
        assert result.status == RunStatus.COMPLETED
        # Built-in tools (search_context, attach_context) are always present
        call_kwargs = mock_llm.call_args
        tools = call_kwargs.kwargs.get("tools", [])
        names = [t["function"]["name"] for t in tools]
        assert "search_context" in names
        assert "attach_context" in names

    @patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock)
    async def test_empty_tools(self, mock_llm):
        mock_llm.return_value = make_text_response("hi")
        thread = FakeThread()
        result = await run_event(thread, MessageEvent("hello"))
        assert result.status == RunStatus.COMPLETED


class TestExecuteToolCallContext:
    """Verify that _execute_tool_call forwards context to static tool handlers."""

    async def test_context_forwarded_to_static_tool(self, register_tool):
        """Context dict reaches execute_system_tool_call when passed through _execute_tool_call."""
        from src.tools import STATIC_TOOLS, ToolDefinition

        received = {}

        async def capture_ctx(**kwargs):
            received.update(kwargs)
            return "ok"

        td = ToolDefinition(
            name="ctx_probe",
            description="probes context",
            parameters={},
            handler=capture_ctx,
            needs_context=True,
        )
        STATIC_TOOLS.append(td)
        try:
            tc = FakeToolCall(
                id="tc-probe",
                function=FakeFunction(name="ctx_probe", arguments="{}"),
            )
            context = {"store": "mock-store", "thread_id": "t-99"}
            result = await _execute_tool_call(tc, context=context)
            assert result["content"] == "ok"
            assert received["_context"] is context
        finally:
            STATIC_TOOLS.remove(td)

    async def test_no_context_when_none(self, register_tool):
        """When context is None, _context is not injected into the handler."""
        received = {}

        def capture(**kwargs):
            received.update(kwargs)
            return "plain"

        register_tool("no_ctx", capture)
        tc = FakeToolCall(
            id="tc-noctx",
            function=FakeFunction(name="no_ctx", arguments="{}"),
        )
        result = await _execute_tool_call(tc, context=None)
        assert result["content"] == "plain"
        assert "_context" not in received


class TestRunEventStoreParam:
    """Verify run_event passes store through to tool execution."""

    @patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock)
    async def test_store_passed_as_context_to_tools(self, mock_llm, register_tool):
        """When store is provided, tools with needs_context=True receive it."""
        from src.tools import STATIC_TOOLS, ToolDefinition

        received = {}

        async def capture_ctx(**kwargs):
            received.update(kwargs)
            return "got it"

        td = ToolDefinition(
            name="store_probe",
            description="probes store in context",
            parameters={},
            handler=capture_ctx,
            needs_context=True,
        )
        STATIC_TOOLS.append(td)
        try:
            tc = FakeToolCall(
                id="tc-sp",
                function=FakeFunction(name="store_probe", arguments="{}"),
            )
            mock_llm.side_effect = [
                make_tool_response([tc]),
                make_text_response("done"),
            ]
            thread = FakeThread(id="t-store")
            fake_store = object()  # sentinel
            result = await run_event(thread, MessageEvent("go"), store=fake_store)
            assert result.status == RunStatus.COMPLETED
            assert received["_context"]["store"] is fake_store
            assert received["_context"]["thread_id"] == "t-store"
        finally:
            STATIC_TOOLS.remove(td)
