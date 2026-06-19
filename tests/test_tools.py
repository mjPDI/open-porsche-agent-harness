from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

import pytest_asyncio
from conftest import FakeFunction, FakeToolCall

from src.tools import (
    STATIC_TOOLS,
    ToolDefinition,
    _attach_context_handler,
    _search_context_handler,
    _update_workflow_handler,
    execute_system_tool_call,
    get_litellm_tools,
    get_tool,
)


class TestToolDefinition:
    def test_to_litellm_format(self):
        t = ToolDefinition(
            name="my_tool",
            description="does stuff",
            parameters={"type": "object", "properties": {"x": {"type": "string"}}},
            handler=lambda: "",
        )
        assert t.to_litellm_format() == {
            "type": "function",
            "function": {
                "name": "my_tool",
                "description": "does stuff",
                "parameters": {
                    "type": "object",
                    "properties": {"x": {"type": "string"}},
                },
            },
        }


class TestGetLitellmTools:
    def test_returns_tools_with_builtins(self):
        """STATIC_TOOLS now has search_context and attach_context so this should never be None."""
        result = get_litellm_tools()
        assert result is not None
        names = [t["function"]["name"] for t in result]
        assert "search_context" in names
        assert "attach_context" in names

    def test_returns_registered_tools_too(self, register_tool):
        """User-registered tools appear alongside the built-in ones."""
        register_tool("a", lambda: "")
        result = get_litellm_tools()
        assert result is not None
        names = [t["function"]["name"] for t in result]
        assert "a" in names


class TestGetTool:
    def test_found(self, register_tool):
        register_tool("echo", lambda msg: msg)
        tool = get_tool("echo")
        assert tool is not None
        assert tool.name == "echo"

    def test_not_found(self):
        assert get_tool("nonexistent") is None


class TestExecuteToolCall:
    async def test_sync_handler(self, register_tool):
        register_tool("add", lambda a, b: str(a + b))
        tc = FakeToolCall(
            id="tc-1", function=FakeFunction(name="add", arguments='{"a": 1, "b": 2}')
        )
        result = await execute_system_tool_call(tc)
        assert result["role"] == "tool"
        assert result["tool_call_id"] == "tc-1"
        assert result["content"] == "3"

    async def test_async_handler(self, register_tool):
        async def greet(name: str) -> str:
            return f"hi {name}"

        register_tool("greet", greet)
        tc = FakeToolCall(
            id="tc-2",
            function=FakeFunction(name="greet", arguments='{"name": "alice"}'),
        )
        result = await execute_system_tool_call(tc)
        assert result["content"] == "hi alice"

    async def test_unknown_tool(self):
        tc = FakeToolCall(
            id="tc-3", function=FakeFunction(name="missing", arguments="{}")
        )
        result = await execute_system_tool_call(tc)
        assert "unknown tool" in result["content"].lower()

    async def test_bad_json_args(self, register_tool):
        register_tool("x", lambda: "")
        tc = FakeToolCall(
            id="tc-4", function=FakeFunction(name="x", arguments="not json")
        )
        result = await execute_system_tool_call(tc)
        assert "could not parse" in result["content"].lower()

    async def test_handler_exception(self, register_tool):
        def explode():
            raise ValueError("boom")

        register_tool("explode", explode)
        tc = FakeToolCall(
            id="tc-5", function=FakeFunction(name="explode", arguments="{}")
        )
        result = await execute_system_tool_call(tc)
        assert "error executing" in result["content"].lower()
        assert "boom" in result["content"]

    async def test_empty_arguments(self, register_tool):
        register_tool("noop", lambda: "ok")
        tc = FakeToolCall(id="tc-6", function=FakeFunction(name="noop", arguments=""))
        result = await execute_system_tool_call(tc)
        assert result["content"] == "ok"


# ---------------------------------------------------------------------------
# needs_context field and context injection
# ---------------------------------------------------------------------------


class TestNeedsContext:
    """Verify the needs_context flag and _context injection plumbing."""

    def test_defaults_to_false(self):
        """ToolDefinition.needs_context defaults to False when not specified."""
        t = ToolDefinition(
            name="plain",
            description="no context",
            parameters={},
            handler=lambda: "ok",
        )
        assert t.needs_context is False

    def test_can_be_set_true(self):
        """ToolDefinition.needs_context can be explicitly set to True."""
        t = ToolDefinition(
            name="ctx",
            description="needs context",
            parameters={},
            handler=lambda: "ok",
            needs_context=True,
        )
        assert t.needs_context is True

    async def test_context_injected_when_needs_context_true(self, register_tool):
        """A tool with needs_context=True receives _context when context is provided."""
        received = {}

        async def capture(**kwargs):
            received.update(kwargs)
            return "captured"

        td = ToolDefinition(
            name="ctx_tool",
            description="captures context",
            parameters={},
            handler=capture,
            needs_context=True,
        )
        STATIC_TOOLS.append(td)
        try:
            tc = FakeToolCall(
                id="tc-ctx",
                function=FakeFunction(name="ctx_tool", arguments="{}"),
            )
            context = {"store": "fake-store", "thread_id": "t-1"}
            result = await execute_system_tool_call(tc, context=context)
            assert result["content"] == "captured"
            assert received["_context"] is context
        finally:
            STATIC_TOOLS.remove(td)

    async def test_no_context_injection_for_regular_tools(self, register_tool):
        """A tool with needs_context=False does NOT get _context injected."""
        received = {}

        def capture(**kwargs):
            received.update(kwargs)
            return "plain"

        register_tool("plain_tool", capture)
        tc = FakeToolCall(
            id="tc-plain",
            function=FakeFunction(name="plain_tool", arguments='{"msg": "hello"}'),
        )
        context = {"store": "fake-store", "thread_id": "t-1"}
        result = await execute_system_tool_call(tc, context=context)
        assert result["content"] == "plain"
        assert "_context" not in received
        assert received["msg"] == "hello"


# ---------------------------------------------------------------------------
# Store fixture and helpers for handler tests
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def store():
    """In-memory store for tool handler tests."""
    from src.store import MessageStore

    s = MessageStore(":memory:")
    await s.init()
    yield s
    await s.close()


async def _make_thread(store, thread_id="t-1"):
    """Create a thread in the store for testing."""
    await store.create_thread(thread_id=thread_id, channel_type="web")


# ---------------------------------------------------------------------------
# search_context handler tests
# ---------------------------------------------------------------------------


class TestSearchContextHandler:
    """Tests for the _search_context_handler tool function."""

    async def test_returns_error_without_context(self):
        """Handler returns error JSON when _context is None."""
        result = await _search_context_handler()
        parsed = json.loads(result)
        assert "error" in parsed

    async def test_search_returns_results(self, store):
        """Handler returns matching items from the store."""
        await store.create_context_item(
            item_id="ci-1",
            kind="text",
            label="Architecture notes",
            content="Microservices design decisions",
        )
        ctx = {"store": store, "thread_id": "t-1"}
        result = await _search_context_handler(_context=ctx, query="architecture")
        parsed = json.loads(result)
        assert parsed["total"] >= 1
        assert any(r["id"] == "ci-1" for r in parsed["results"])

    async def test_search_filters_by_kind(self, store):
        """Handler filters results by kind."""
        await store.create_context_item(
            item_id="ci-2",
            kind="transcript",
            label="Standup notes",
            content="Daily standup transcript",
        )
        await store.create_context_item(
            item_id="ci-3",
            kind="text",
            label="Some text",
            content="Not a transcript",
        )
        ctx = {"store": store, "thread_id": "t-1"}
        result = await _search_context_handler(_context=ctx, kind="transcript")
        parsed = json.loads(result)
        assert all(r["kind"] == "transcript" for r in parsed["results"])

    async def test_search_resolves_group_name(self, store):
        """Handler resolves a group name to group_id for filtering."""
        await store.create_context_group("g-1", "Engineering")
        await store.create_context_item(
            item_id="ci-4",
            kind="text",
            label="Eng doc",
            content="Engineering content",
            group_id="g-1",
        )
        await store.create_context_item(
            item_id="ci-5",
            kind="text",
            label="Other doc",
            content="Other content",
        )
        ctx = {"store": store, "thread_id": "t-1"}
        result = await _search_context_handler(_context=ctx, group="engineering")
        parsed = json.loads(result)
        assert all(r["id"] == "ci-4" for r in parsed["results"])


# ---------------------------------------------------------------------------
# attach_context handler tests
# ---------------------------------------------------------------------------


class TestAttachContextHandler:
    """Tests for the _attach_context_handler tool function."""

    async def test_returns_error_without_context(self):
        """Handler returns error JSON when _context is None."""
        result = await _attach_context_handler(context_ids=["ci-1"])
        parsed = json.loads(result)
        assert "error" in parsed

    async def test_attach_items(self, store):
        """Handler attaches context items to a thread."""
        await _make_thread(store, "t-1")
        await store.create_context_item(
            item_id="ci-10",
            kind="text",
            label="Doc A",
            content="Content A",
        )
        ctx = {"store": store, "thread_id": "t-1"}
        result = await _attach_context_handler(_context=ctx, context_ids=["ci-10"])
        parsed = json.loads(result)
        assert parsed["thread_id"] == "t-1"
        assert "ci-10" in parsed["attached"]
        assert parsed["total_attached"] >= 1

    async def test_merge_mode_preserves_existing(self, store):
        """With replace=False (default), existing attachments are preserved."""
        await _make_thread(store, "t-2")
        await store.create_context_item(
            item_id="ci-20", kind="text", label="A", content="A"
        )
        await store.create_context_item(
            item_id="ci-21", kind="text", label="B", content="B"
        )
        # Attach the first item directly
        await store.set_thread_context("t-2", ["ci-20"])

        ctx = {"store": store, "thread_id": "t-2"}
        result = await _attach_context_handler(
            _context=ctx, context_ids=["ci-21"], replace=False
        )
        parsed = json.loads(result)
        assert "ci-20" in parsed["attached"]
        assert "ci-21" in parsed["attached"]

    async def test_replace_mode_replaces_existing(self, store):
        """With replace=True, existing attachments are replaced entirely."""
        await _make_thread(store, "t-3")
        await store.create_context_item(
            item_id="ci-30", kind="text", label="Old", content="Old"
        )
        await store.create_context_item(
            item_id="ci-31", kind="text", label="New", content="New"
        )
        # Attach the first item directly
        await store.set_thread_context("t-3", ["ci-30"])

        ctx = {"store": store, "thread_id": "t-3"}
        result = await _attach_context_handler(
            _context=ctx, context_ids=["ci-31"], replace=True
        )
        parsed = json.loads(result)
        assert parsed["attached"] == ["ci-31"]
        assert parsed["total_attached"] == 1


# ---------------------------------------------------------------------------
# update_workflow handler tests
# ---------------------------------------------------------------------------


@dataclass
class FakeWorkflowThread:
    """Minimal thread stub for workflow tool tests."""

    id: str = "t-wf-test"
    metadata: dict[str, Any] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)
    _store: Any = None
    _subscribers: list[asyncio.Queue] = field(default_factory=list)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=64)
        self._subscribers.append(q)
        return q

    async def emit(self, event_type: str, data: Any = None) -> None:
        event = {"type": event_type, "data": data}
        for q in self._subscribers:
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass

    async def add_message(self, role: str, content: str, **kwargs) -> None:
        self.history.append({"role": role, "content": content})


class FakeSkillLoader:
    """Minimal skill loader stub for update_workflow tests."""

    def __init__(self, skill=None):
        self._skill = skill

    def get_skill(self, name: str):
        return self._skill


class TestUpdateWorkflowHandler:
    """Tests for the deprecated _update_workflow_handler tool function.

    The handler is no longer registered in STATIC_TOOLS (the harness now
    auto-advances via _drain_queue), but the code is kept for backward
    compatibility. These tests verify the handler still works correctly
    if called directly.
    """

    async def test_returns_error_without_context(self):
        result = await _update_workflow_handler(status="completed")
        parsed = json.loads(result)
        assert "error" in parsed

    async def test_returns_error_without_thread(self):
        ctx = {"store": None, "thread_id": "t-1", "skill_loader": None}
        result = await _update_workflow_handler(_context=ctx, status="completed")
        parsed = json.loads(result)
        assert "error" in parsed

    async def test_returns_error_without_skill_loader(self):
        thread = FakeWorkflowThread()
        ctx = {"store": None, "thread_id": "t-1", "thread": thread}
        result = await _update_workflow_handler(_context=ctx, status="completed")
        parsed = json.loads(result)
        assert "error" in parsed

    async def test_rejects_non_completed_status(self):
        thread = FakeWorkflowThread()
        loader = FakeSkillLoader()
        ctx = {
            "store": None,
            "thread_id": "t-1",
            "thread": thread,
            "skill_loader": loader,
        }
        result = await _update_workflow_handler(_context=ctx, status="running")
        parsed = json.loads(result)
        assert "error" in parsed
        assert "Only status='completed'" in parsed["error"]

    async def test_returns_error_without_active_workflow(self):
        from src.skills import GraphEdge, GraphNode, SkillDefinition, SkillGraph

        thread = FakeWorkflowThread()
        graph = SkillGraph(
            initial="summarize",
            nodes={"summarize": GraphNode(name="summarize", directive="Do work")},
            edges=[GraphEdge(from_node="summarize", to_node="done", label="Done")],
            happy_path=["summarize"],
        )
        skill = SkillDefinition(
            name="test-skill",
            description="Test",
            instructions="# Test",
            graph=graph,
            has_graph=True,
        )
        loader = FakeSkillLoader(skill)
        ctx = {
            "store": None,
            "thread_id": "t-1",
            "thread": thread,
            "skill_loader": loader,
        }

        result = await _update_workflow_handler(_context=ctx, status="completed")
        parsed = json.loads(result)
        assert "error" in parsed
        assert "No active workflow" in parsed["error"]

    async def test_marks_node_completed(self):
        """Agent can mark current node as completed via the tool."""
        from src.skills import (
            GraphEdge,
            GraphNode,
            SkillDefinition,
            SkillGraph,
            TraversalEntry,
            WorkflowState,
            get_workflow_state,
            set_workflow_state,
        )

        thread = FakeWorkflowThread()
        # Add an assistant message for summary extraction
        thread.history.append({"role": "assistant", "content": "Here is the summary."})
        q = thread.subscribe()

        # Set up active workflow
        state = WorkflowState(
            skill="test-skill",
            node="summarize",
            workflow_started_at="2026-06-18T00:00:00Z",
            traversal=[
                TraversalEntry(
                    node="summarize",
                    status="in_progress",
                    started_at="2026-06-18T00:00:00Z",
                    visit=1,
                ),
            ],
        )
        set_workflow_state(thread, state)

        graph = SkillGraph(
            initial="summarize",
            nodes={
                "summarize": GraphNode(name="summarize", directive="Do work"),
                "publish": GraphNode(name="publish", directive="Publish"),
            },
            edges=[
                GraphEdge(from_node="summarize", to_node="publish", label="Approve"),
            ],
            happy_path=["summarize", "publish"],
        )
        skill = SkillDefinition(
            name="test-skill",
            description="Test",
            instructions="# Test",
            graph=graph,
            has_graph=True,
        )
        loader = FakeSkillLoader(skill)
        ctx = {
            "store": None,
            "thread_id": thread.id,
            "thread": thread,
            "skill_loader": loader,
        }

        result = await _update_workflow_handler(
            _context=ctx, status="completed", summary="Work done"
        )
        parsed = json.loads(result)
        assert parsed["action"] == "node_completed"
        assert parsed["node"] == "summarize"
        assert parsed["is_terminal"] is False
        assert len(parsed["edges"]) == 1
        assert parsed["edges"][0]["label"] == "Approve"

        # Verify SSE events were emitted
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        event_types = [e["type"] for e in events]
        assert "node_completed" in event_types
        assert "gate_reached" in event_types

        # Verify workflow state updated
        new_state = get_workflow_state(thread)
        assert new_state.traversal[0].status == "in_review"
        assert new_state.traversal[0].summary == "Work done"
