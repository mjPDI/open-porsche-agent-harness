"""Tests for _drain_queue — the background event processing loop."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from src.agent_runloop import RunResult, RunStatus
from src.events import CronResultEvent, ErrorEvent, MessageEvent
from src.thread import Thread, _drain_queue


def _make_thread() -> Thread:
    return Thread(id="test-thread")


def _make_result(
    event, *, status=RunStatus.COMPLETED, steps=1, content="ok", pending=None
):
    return RunResult(
        status=status,
        content=content,
        event=event,
        steps_taken=steps,
        pending_tool_calls=pending or [],
    )


@pytest.fixture
def mock_run_event():
    with patch("src.thread.run_event", new_callable=AsyncMock) as mock:
        yield mock


# ---------- Happy path ----------


@pytest.mark.asyncio
async def test_processes_single_event(mock_run_event):
    thread = _make_thread()
    event = MessageEvent("hello")
    mock_run_event.return_value = _make_result(event)

    task = asyncio.create_task(_drain_queue(thread, model="test-model"))
    await thread._queue.put(event)
    await thread._queue.join()
    task.cancel()

    mock_run_event.assert_called_once_with(
        thread,
        event,
        model="test-model",
        api_base=None,
        approval_config=None,
        mcp_registry=None,
        system_prompt_override=None,
        pre_user_content=None,
        store=None,
        skill_loader=None,
    )


# ---------- FIFO ordering ----------


@pytest.mark.asyncio
async def test_processes_events_in_fifo_order(mock_run_event):
    thread = _make_thread()
    events = [MessageEvent(f"msg-{i}") for i in range(3)]
    call_order = []

    async def track_order(
        t, e, *, model, api_base=None, approval_config=None, mcp_registry=None, **kwargs
    ):
        call_order.append(e.data["content"])
        return _make_result(e)

    mock_run_event.side_effect = track_order

    task = asyncio.create_task(_drain_queue(thread, model="test-model"))
    for e in events:
        await thread._queue.put(e)
    await thread._queue.join()
    task.cancel()

    assert call_order == ["msg-0", "msg-1", "msg-2"]


# ---------- Sequential (not concurrent) ----------


@pytest.mark.asyncio
async def test_processes_events_sequentially(mock_run_event):
    """Events must not overlap — the next one starts only after the previous finishes."""
    thread = _make_thread()
    events = [MessageEvent(f"msg-{i}") for i in range(3)]
    active = []
    max_concurrent = 0

    async def slow_handler(
        t, e, *, model, api_base=None, approval_config=None, mcp_registry=None, **kwargs
    ):
        active.append(1)
        nonlocal max_concurrent
        max_concurrent = max(max_concurrent, len(active))
        await asyncio.sleep(0.01)
        active.pop()
        return _make_result(e)

    mock_run_event.side_effect = slow_handler

    task = asyncio.create_task(_drain_queue(thread, model="test-model"))
    for e in events:
        await thread._queue.put(e)
    await thread._queue.join()
    task.cancel()

    assert max_concurrent == 1


# ---------- Status logging ----------


@pytest.mark.asyncio
async def test_completed_status_logs(mock_run_event):
    thread = _make_thread()
    event = MessageEvent("hello")
    mock_run_event.return_value = _make_result(
        event, status=RunStatus.COMPLETED, steps=3
    )

    with patch("src.thread.logger") as mock_logger:
        task = asyncio.create_task(_drain_queue(thread, model="test-model"))
        await thread._queue.put(event)
        await thread._queue.join()
        task.cancel()

    # Check that event_completed was logged
    log_calls = {c[0][0] for c in mock_logger.info.call_args_list}
    assert "event_completed" in log_calls


@pytest.mark.asyncio
async def test_interrupted_status_logs_warning(mock_run_event):
    thread = _make_thread()
    event = MessageEvent("hello")
    mock_run_event.return_value = _make_result(
        event, status=RunStatus.INTERRUPTED, steps=25, pending=[{"id": "tc1"}]
    )

    with patch("src.thread.logger") as mock_logger:
        task = asyncio.create_task(_drain_queue(thread, model="test-model"))
        await thread._queue.put(event)
        await thread._queue.join()
        task.cancel()

    log_calls = {c[0][0] for c in mock_logger.warning.call_args_list}
    assert "agent_interrupted" in log_calls


@pytest.mark.asyncio
async def test_error_status_logs_error(mock_run_event):
    thread = _make_thread()
    event = MessageEvent("hello")
    mock_run_event.return_value = _make_result(
        event, status=RunStatus.ERROR, content="something broke"
    )

    with patch("src.thread.logger") as mock_logger:
        task = asyncio.create_task(_drain_queue(thread, model="test-model"))
        await thread._queue.put(event)
        await thread._queue.join()
        task.cancel()

    log_calls = {c[0][0] for c in mock_logger.error.call_args_list}
    assert "agent_error" in log_calls


# ---------- Exception resilience ----------


@pytest.mark.asyncio
async def test_exception_does_not_kill_loop(mock_run_event):
    """If run_event raises, the loop must survive and process the next event."""
    thread = _make_thread()
    event1 = MessageEvent("explode")
    event2 = MessageEvent("recover")

    mock_run_event.side_effect = [
        RuntimeError("boom"),
        _make_result(event2),
    ]

    task = asyncio.create_task(_drain_queue(thread, model="test-model"))
    await thread._queue.put(event1)
    await thread._queue.put(event2)
    await thread._queue.join()
    task.cancel()

    assert mock_run_event.call_count == 2


@pytest.mark.asyncio
async def test_task_done_called_on_exception(mock_run_event):
    """task_done() must fire even when run_event raises, or queue.join() would hang."""
    thread = _make_thread()
    event = MessageEvent("explode")
    mock_run_event.side_effect = RuntimeError("boom")

    task = asyncio.create_task(_drain_queue(thread, model="test-model"))
    await thread._queue.put(event)

    # If task_done isn't called, this will hang and the test will timeout
    await asyncio.wait_for(thread._queue.join(), timeout=2.0)
    task.cancel()


# ---------- Cancellation ----------


@pytest.mark.asyncio
async def test_cancellation_is_clean():
    """The drain task should cancel without raising when no events are pending."""
    thread = _make_thread()
    task = asyncio.create_task(_drain_queue(thread, model="test-model"))

    # Let it start waiting on queue.get()
    await asyncio.sleep(0.01)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


# ---------- Mixed event types ----------


@pytest.mark.asyncio
async def test_handles_different_event_types(mock_run_event):
    thread = _make_thread()
    events = [
        MessageEvent("hello"),
        CronResultEvent("nightly-build", "success", "all green"),
        ErrorEvent("disk full", "storage subsystem"),
    ]
    mock_run_event.side_effect = [_make_result(e) for e in events]

    task = asyncio.create_task(_drain_queue(thread, model="test-model"))
    for e in events:
        await thread._queue.put(e)
    await thread._queue.join()
    task.cancel()

    assert mock_run_event.call_count == 3
