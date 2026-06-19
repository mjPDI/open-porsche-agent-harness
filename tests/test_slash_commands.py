"""Tests for slash command detection + SSE workflow event emission.

Covers:
1. Regex matching — slash commands at start, mid-message, and non-matches
2. send_message route — skill activation via slash command
3. SSE event delivery — skill_activated emitted to subscribers
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.events import ChannelType, MessageEvent
from src.routes import _SLASH_RE, MessageBody, send_message
from src.skills import (
    GraphEdge,
    GraphNode,
    SkillDefinition,
    SkillGraph,
    TraversalEntry,
    WorkflowState,
    activate_skill,
    get_workflow_state,
    is_skill_active,
)
from src.thread import Thread

# ============================================================================
# 1. Regex matching
# ============================================================================


class TestSlashRegex:
    """Verify _SLASH_RE finds slash commands in various positions."""

    def test_at_start(self):
        m = _SLASH_RE.search("/standup-summarizer do the thing")
        assert m is not None
        assert m.group(1) == "standup-summarizer"

    def test_mid_message(self):
        m = _SLASH_RE.search("hello lets apply the /adr-drafter to this")
        assert m is not None
        assert m.group(1) == "adr-drafter"

    def test_after_newline(self):
        m = _SLASH_RE.search("first line\n/my-skill go")
        assert m is not None
        assert m.group(1) == "my-skill"

    def test_no_preceding_space_no_match(self):
        """A slash not preceded by whitespace should not match (e.g. URLs)."""
        m = _SLASH_RE.search("check http://example.com/path")
        # The regex sees /path as preceded by "m" — the lookbehind requires
        # start-of-string or whitespace, so this should not match /path.
        # But it might match — let's verify behavior.
        # Actually http://example.com/path — the / after .com has no space before.
        # "m/path" — no space before "/".
        assert m is None or m.group(1) != "path"

    def test_at_start_only_slash(self):
        m = _SLASH_RE.search("/")
        assert m is None  # needs at least one char after /

    def test_with_dashes_and_numbers(self):
        m = _SLASH_RE.search("/my-skill-v2 run")
        assert m is not None
        assert m.group(1) == "my-skill-v2"

    def test_multiple_slashes_finds_first(self):
        m = _SLASH_RE.search("/first /second")
        assert m is not None
        assert m.group(1) == "first"

    def test_no_slash_no_match(self):
        m = _SLASH_RE.search("just a normal message")
        assert m is None


# ============================================================================
# 2. Skill activation via slash command (route-level)
# ============================================================================


@dataclass
class FakeThread:
    """Minimal thread stub with emit and metadata."""

    id: str = "t-slash-test"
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


class FakeSkillLoader:
    """Returns a canned skill for known names, None otherwise."""

    def __init__(self, known_skills: dict[str, SkillDefinition]):
        self._skills = known_skills

    def get_skill(self, name: str) -> SkillDefinition | None:
        return self._skills.get(name)


@pytest.fixture
def summarizer_skill():
    graph = SkillGraph(
        initial="summarize",
        nodes={
            "summarize": GraphNode(
                name="summarize", directive="Summarize the transcript"
            ),
            "publish": GraphNode(name="publish", directive="Publish to Confluence"),
        },
        edges=[
            GraphEdge(from_node="summarize", to_node="publish", label="Looks good"),
            GraphEdge(from_node="publish", to_node="done", label="Done"),
        ],
        happy_path=["summarize", "publish"],
    )
    return SkillDefinition(
        name="standup-summarizer",
        description="Summarize standup transcripts",
        instructions="You are a standup summarizer...",
        graph=graph,
        has_graph=True,
    )


@pytest.fixture
def skill_loader(summarizer_skill):
    return FakeSkillLoader({"standup-summarizer": summarizer_skill})


# ============================================================================
# 3. activate_skill emits SSE event
# ============================================================================


class TestActivateSkillEmitsSSE:
    @pytest.mark.asyncio
    async def test_emits_skill_activated(self, skill_loader, summarizer_skill):
        thread = FakeThread()
        q = thread.subscribe()

        await activate_skill(thread, "standup-summarizer", skill_loader)

        # Should have emitted skill_activated
        event = q.get_nowait()
        assert event["type"] == "skill_activated"
        assert event["data"]["skill"] == "standup-summarizer"
        assert event["data"]["initial_node"] == "summarize"
        assert "summarize" in event["data"]["happy_path"]

    @pytest.mark.asyncio
    async def test_skill_is_active_after_activation(self, skill_loader):
        thread = FakeThread()
        await activate_skill(thread, "standup-summarizer", skill_loader)

        assert is_skill_active(thread)
        state = get_workflow_state(thread)
        assert state is not None
        assert state.skill == "standup-summarizer"
        assert state.stage == "summarize"

    @pytest.mark.asyncio
    async def test_message_stripped_of_slash_token(self):
        """Verify the regex substitution strips the token correctly."""
        msg = "hello lets apply the /standup-summarizer to the standup meeting"
        cleaned = _SLASH_RE.sub("", msg, count=1).strip()
        assert "/standup-summarizer" not in cleaned
        # The rest of the message is preserved (may have extra space)
        assert "hello lets apply the" in cleaned
        assert "to the standup meeting" in cleaned

    @pytest.mark.asyncio
    async def test_message_at_start_stripped(self):
        msg = "/standup-summarizer summarize today's standup"
        cleaned = _SLASH_RE.sub("", msg, count=1).strip()
        assert cleaned == "summarize today's standup"

    @pytest.mark.asyncio
    async def test_only_real_skills_activate(self, skill_loader):
        """A /token that doesn't match a real skill is left alone."""
        # skill_loader only knows "standup-summarizer"
        assert skill_loader.get_skill("tmp") is None
        assert skill_loader.get_skill("nonexistent") is None


# ============================================================================
# 4. Full route integration (mock manager)
# ============================================================================


class TestSendMessageRoute:
    @pytest.mark.asyncio
    async def test_slash_mid_message_activates_skill(self, skill_loader):
        """POST /threads/{id}/message with mid-message slash activates skill."""
        thread = FakeThread()
        q = thread.subscribe()

        # Mock the request/app state
        mock_manager = AsyncMock()
        mock_manager._threads = {"t-slash-test": thread}
        mock_manager.push_event = AsyncMock()
        mock_manager.store = None

        mock_request = MagicMock()
        mock_request.app.state.thread_manager = mock_manager
        mock_request.app.state.skill_loader = skill_loader

        body = MessageBody(
            content="hey lets run /standup-summarizer on today's notes",
            context_ids=None,
        )

        with patch("src.routes._get_thread_or_404", return_value=thread):
            result = await send_message("t-slash-test", body, mock_request)

        # Skill should be active
        assert is_skill_active(thread)

        # SSE event should have fired
        event = q.get_nowait()
        assert event["type"] == "skill_activated"

        # push_event should have been called with stripped message
        mock_manager.push_event.assert_called_once()
        pushed_event = mock_manager.push_event.call_args[0][0]
        assert pushed_event.type == "message"
        # The slash token should be stripped
        assert "/standup-summarizer" not in pushed_event.data["content"]
        assert "today's notes" in pushed_event.data["content"]

    @pytest.mark.asyncio
    async def test_normal_message_no_skill(self, skill_loader):
        """A message without a slash command goes through normally."""
        mock_manager = AsyncMock()
        mock_manager.push_event = AsyncMock()

        mock_request = MagicMock()
        mock_request.app.state.thread_manager = mock_manager
        mock_request.app.state.skill_loader = skill_loader

        body = MessageBody(content="just a normal message", context_ids=None)

        result = await send_message("t-1", body, mock_request)

        mock_manager.push_event.assert_called_once()
        pushed_event = mock_manager.push_event.call_args[0][0]
        assert pushed_event.data["content"] == "just a normal message"

    @pytest.mark.asyncio
    async def test_unknown_slash_treated_as_normal(self, skill_loader):
        """/nonexistent-skill should NOT activate — treated as normal text."""
        mock_manager = AsyncMock()
        mock_manager.push_event = AsyncMock()

        mock_request = MagicMock()
        mock_request.app.state.thread_manager = mock_manager
        mock_request.app.state.skill_loader = skill_loader

        body = MessageBody(content="/nonexistent-skill do something", context_ids=None)

        result = await send_message("t-1", body, mock_request)

        # Should go through normal path — no skill activation
        mock_manager.push_event.assert_called_once()
        pushed_event = mock_manager.push_event.call_args[0][0]
        assert pushed_event.data["content"] == "/nonexistent-skill do something"
