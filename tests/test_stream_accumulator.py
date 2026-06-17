"""Tests for stream_accumulator — chunk reassembly logic."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from src.stream_accumulator import AccumulatedMessage, accumulate_stream

# --- Fake chunk objects mimicking litellm streaming ---


@dataclass
class FakeDelta:
    content: str | None = None
    tool_calls: list[Any] | None = None


@dataclass
class FakeStreamChoice:
    delta: FakeDelta
    finish_reason: str | None = None
    index: int = 0


@dataclass
class FakeChunk:
    choices: list[FakeStreamChoice]


@dataclass
class FakeToolCallDelta:
    index: int = 0
    id: str | None = None
    function: Any = None


@dataclass
class FakeFunctionDelta:
    name: str | None = None
    arguments: str | None = None


# --- Helper to make an async generator from a list ---


async def chunks_from(items: list[FakeChunk]):
    for item in items:
        yield item


# --- Tests ---


class TestContentAccumulation:
    @pytest.mark.asyncio
    async def test_simple_text(self):
        stream = chunks_from(
            [
                FakeChunk(
                    choices=[FakeStreamChoice(delta=FakeDelta(content="Hello "))]
                ),
                FakeChunk(
                    choices=[FakeStreamChoice(delta=FakeDelta(content="world!"))]
                ),
                FakeChunk(
                    choices=[FakeStreamChoice(delta=FakeDelta(), finish_reason="stop")]
                ),
            ]
        )
        result = await accumulate_stream(stream)
        assert result.content == "Hello world!"
        assert result.tool_calls is None
        assert result.finish_reason == "stop"

    @pytest.mark.asyncio
    async def test_content_deltas_emitted(self):
        deltas = []

        async def on_delta(text: str):
            deltas.append(text)

        stream = chunks_from(
            [
                FakeChunk(choices=[FakeStreamChoice(delta=FakeDelta(content="a"))]),
                FakeChunk(choices=[FakeStreamChoice(delta=FakeDelta(content="b"))]),
                FakeChunk(choices=[FakeStreamChoice(delta=FakeDelta(content="c"))]),
                FakeChunk(
                    choices=[FakeStreamChoice(delta=FakeDelta(), finish_reason="stop")]
                ),
            ]
        )
        result = await accumulate_stream(stream, on_content_delta=on_delta)
        assert result.content == "abc"
        assert deltas == ["a", "b", "c"]

    @pytest.mark.asyncio
    async def test_empty_stream(self):
        stream = chunks_from([])
        result = await accumulate_stream(stream)
        assert result.content == ""
        assert result.tool_calls is None


class TestToolCallAccumulation:
    @pytest.mark.asyncio
    async def test_single_tool_call(self):
        stream = chunks_from(
            [
                FakeChunk(
                    choices=[FakeStreamChoice(delta=FakeDelta(content="Let me search"))]
                ),
                FakeChunk(
                    choices=[
                        FakeStreamChoice(
                            delta=FakeDelta(
                                tool_calls=[
                                    FakeToolCallDelta(
                                        index=0,
                                        id="call_1",
                                        function=FakeFunctionDelta(
                                            name="jira_", arguments=""
                                        ),
                                    )
                                ]
                            )
                        )
                    ]
                ),
                FakeChunk(
                    choices=[
                        FakeStreamChoice(
                            delta=FakeDelta(
                                tool_calls=[
                                    FakeToolCallDelta(
                                        index=0,
                                        function=FakeFunctionDelta(
                                            name="search", arguments='{"qu'
                                        ),
                                    )
                                ]
                            )
                        )
                    ]
                ),
                FakeChunk(
                    choices=[
                        FakeStreamChoice(
                            delta=FakeDelta(
                                tool_calls=[
                                    FakeToolCallDelta(
                                        index=0,
                                        function=FakeFunctionDelta(
                                            arguments='ery": "VPPA"}'
                                        ),
                                    )
                                ]
                            )
                        )
                    ]
                ),
                FakeChunk(
                    choices=[
                        FakeStreamChoice(delta=FakeDelta(), finish_reason="tool_calls")
                    ]
                ),
            ]
        )
        result = await accumulate_stream(stream)
        assert result.content == "Let me search"
        assert result.tool_calls is not None
        assert len(result.tool_calls) == 1
        assert result.tool_calls[0]["id"] == "call_1"
        assert result.tool_calls[0]["function"]["name"] == "jira_search"
        assert result.tool_calls[0]["function"]["arguments"] == '{"query": "VPPA"}'
        assert result.finish_reason == "tool_calls"

    @pytest.mark.asyncio
    async def test_multiple_tool_calls(self):
        stream = chunks_from(
            [
                FakeChunk(
                    choices=[
                        FakeStreamChoice(
                            delta=FakeDelta(
                                tool_calls=[
                                    FakeToolCallDelta(
                                        index=0,
                                        id="call_1",
                                        function=FakeFunctionDelta(
                                            name="tool_a", arguments="{}"
                                        ),
                                    )
                                ]
                            )
                        )
                    ]
                ),
                FakeChunk(
                    choices=[
                        FakeStreamChoice(
                            delta=FakeDelta(
                                tool_calls=[
                                    FakeToolCallDelta(
                                        index=1,
                                        id="call_2",
                                        function=FakeFunctionDelta(
                                            name="tool_b", arguments="{}"
                                        ),
                                    )
                                ]
                            )
                        )
                    ]
                ),
                FakeChunk(
                    choices=[
                        FakeStreamChoice(delta=FakeDelta(), finish_reason="tool_calls")
                    ]
                ),
            ]
        )
        result = await accumulate_stream(stream)
        assert result.tool_calls is not None
        assert len(result.tool_calls) == 2
        assert result.tool_calls[0]["function"]["name"] == "tool_a"
        assert result.tool_calls[1]["function"]["name"] == "tool_b"

    @pytest.mark.asyncio
    async def test_tool_start_callback(self):
        started = []

        async def on_start(tool_id: str, name: str):
            started.append((tool_id, name))

        stream = chunks_from(
            [
                FakeChunk(
                    choices=[
                        FakeStreamChoice(
                            delta=FakeDelta(
                                tool_calls=[
                                    FakeToolCallDelta(
                                        index=0,
                                        id="call_1",
                                        function=FakeFunctionDelta(
                                            name="search", arguments=""
                                        ),
                                    )
                                ]
                            )
                        )
                    ]
                ),
                FakeChunk(
                    choices=[
                        FakeStreamChoice(
                            delta=FakeDelta(
                                tool_calls=[
                                    FakeToolCallDelta(
                                        index=0,
                                        function=FakeFunctionDelta(
                                            arguments='{"q": "x"}'
                                        ),
                                    )
                                ]
                            )
                        )
                    ]
                ),
                FakeChunk(
                    choices=[
                        FakeStreamChoice(delta=FakeDelta(), finish_reason="tool_calls")
                    ]
                ),
            ]
        )
        await accumulate_stream(stream, on_tool_start=on_start)
        assert started == [("call_1", "search")]
