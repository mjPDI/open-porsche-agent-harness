from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any

import structlog

from .agent_runloop import DEFAULT_MODEL, RunStatus, run_event
from .events import Event

logger = structlog.get_logger()


@dataclass
class Thread:
    """A single conversation thread with its own sequential event queue.

    Each thread maintains a conversation history and a FIFO queue of events.
    Events are processed one at a time by a background drain task, ensuring
    the agent handles things sequentially within a conversation — even if
    multiple events arrive concurrently.
    """

    #: Unique identifier for this thread.
    id: str

    #: Full conversation history sent to the LLM on each invocation.
    #: Contains user, assistant, and tool messages in chronological order.
    history: list[dict[str, Any]] = field(default_factory=list)

    #: FIFO queue of pending events. Drained one at a time by ``_task``.
    _queue: asyncio.Queue[Event] = field(default_factory=asyncio.Queue)

    #: Background asyncio task running ``_drain_queue``. Created when the
    #: thread is first registered with a ``ThreadManager``.
    _task: asyncio.Task | None = field(default=None, repr=False)


async def _drain_queue(
    thread: Thread,
    model: str,
) -> None:
    """Background task that processes events sequentially for a thread."""
    while True:
        event = await thread._queue.get()
        logger.info(
            "event_received",
            thread_id=thread.id,
            event_id=event.id,
            event_type=event.type,
        )
        try:
            result = await run_event(thread, event, model=model)
            if result.status == RunStatus.COMPLETED:
                logger.info(
                    "event_completed",
                    thread_id=thread.id,
                    event_id=event.id,
                    event_type=event.type,
                    steps=result.steps_taken,
                )
            elif result.status == RunStatus.INTERRUPTED:
                logger.warning(
                    "agent_interrupted",
                    thread_id=thread.id,
                    steps=result.steps_taken,
                    pending_tool_calls=result.pending_tool_calls,
                )
            elif result.status == RunStatus.ERROR:
                logger.error("agent_error", thread_id=thread.id, content=result.content)
        except Exception as exc:
            logger.exception(
                "event_processing_failed", thread_id=thread.id, event_id=event.id
            )
        finally:
            thread._queue.task_done()


class ThreadManager:
    """Manages conversation threads and their event queues.

    Usage:
        manager = ThreadManager()

        # Start a new conversation — returns the generated thread ID
        thread_id = await manager.push_event(MessageEvent("Hello!"))

        # Continue an existing conversation
        await manager.push_event(MessageEvent("Follow up"), thread_id=thread_id)
    """

    def __init__(self, model: str = DEFAULT_MODEL) -> None:
        self.model = model
        self._threads: dict[str, Thread] = {}

    def _create_thread(self) -> Thread:
        """Create a new thread with a generated UUID and start its drain task."""
        thread_id = uuid.uuid4().hex
        thread = Thread(id=thread_id)
        thread._task = asyncio.create_task(_drain_queue(thread, self.model))
        self._threads[thread_id] = thread
        logger.info("thread_created", thread_id=thread_id)
        return thread

    async def push_event(self, event: Event, *, thread_id: str | None = None) -> str:
        """Enqueue an event for processing.

        Args:
            event: The event to process.
            thread_id: If provided, push to an existing thread.
                If None, create a new thread.

        Returns:
            The thread ID (newly created or existing).

        Raises:
            KeyError: If ``thread_id`` is provided but doesn't exist.
        """
        if thread_id is None:
            thread = self._create_thread()
        else:
            thread = self._threads.get(thread_id)
            if thread is None:
                raise KeyError(f"Thread '{thread_id}' not found")

        await thread._queue.put(event)
        return thread.id

    async def wait_for_thread(self, thread_id: str) -> None:
        """Wait until all queued events on a thread are processed."""
        if thread_id in self._threads:
            await self._threads[thread_id]._queue.join()

    def get_history(self, thread_id: str) -> list[dict[str, Any]]:
        """Return the conversation history for a thread."""
        if thread_id in self._threads:
            return self._threads[thread_id].history
        return []

    async def shutdown(self) -> None:
        """Cancel all background drain tasks."""
        for thread in self._threads.values():
            if thread._task:
                thread._task.cancel()
        self._threads.clear()
