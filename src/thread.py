from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from enum import StrEnum, auto
from typing import Any

import structlog

from .agent_runloop import DEFAULT_MODEL, RunStatus, run_event
from .communication_channels.base import ChannelAdapter
from .config import ApprovalConfig
from .events import Event, EventType


class ThreadState(StrEnum):
    ACTIVE = auto()
    AWAITING_APPROVAL = auto()


logger = structlog.get_logger()


@dataclass
class _FunctionProxy:
    """Minimal function proxy for execute_system_tool_call."""

    name: str
    arguments: str


@dataclass
class _ToolCallProxy:
    """Minimal tool call proxy for execute_system_tool_call."""

    id: str
    function: _FunctionProxy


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

    #: Arbitrary metadata for this thread.
    metadata: dict[str, Any] = field(default_factory=dict)

    #: Current state of the thread.
    state: ThreadState = ThreadState.ACTIVE

    #: Pending approval requests, if any.
    pending_approval: list[dict[str, Any]] | None = None

    #: FIFO queue of pending events. Drained one at a time by ``_task``.
    _queue: asyncio.Queue[Event] = field(default_factory=asyncio.Queue)

    #: Background asyncio task running ``_drain_queue``. Created when the
    #: thread is first registered with a ``ThreadManager``.
    _task: asyncio.Task | None = field(default=None, repr=False)


async def _drain_queue(
    thread: Thread,
    model: str,
    adapter: ChannelAdapter | None = None,
    approval_config: ApprovalConfig | None = None,
    api_base: str | None = None,
) -> None:
    """Background task that processes events sequentially for a thread."""
    while True:
        # --- Approval wait with timeout ---
        if thread.state == ThreadState.AWAITING_APPROVAL:
            try:
                timeout = approval_config.timeout_seconds if approval_config else 180
                event = await asyncio.wait_for(thread._queue.get(), timeout=timeout)
            except asyncio.TimeoutError:
                logger.warning(
                    "approval_timeout",
                    thread_id=thread.id,
                )
                thread.pending_approval = None
                thread.state = ThreadState.ACTIVE
                if adapter:
                    await adapter.send(
                        thread.id,
                        "Approval timed out \u2014 no action was taken.",
                    )
                continue

            # Resolve approval
            await _handle_approval(
                thread, event, model, adapter, approval_config, api_base
            )
            thread._queue.task_done()
            continue

        # --- Normal event processing ---
        event = await thread._queue.get()
        logger.info(
            "event_received",
            thread_id=thread.id,
            event_id=event.id,
            event_type=event.type,
        )
        try:
            result = await run_event(
                thread,
                event,
                model=model,
                api_base=api_base,
                approval_config=approval_config,
            )
            if result.status == RunStatus.COMPLETED:
                logger.info(
                    "event_completed",
                    thread_id=thread.id,
                    event_id=event.id,
                    event_type=event.type,
                    steps=result.steps_taken,
                )
                if adapter and event.type in adapter.respond_to:
                    await adapter.send(thread.id, result.content)
                # Notify for any notify-level tool calls
                if adapter and result.notify_actions:
                    actions = ", ".join(result.notify_actions)
                    await adapter.send(
                        thread.id,
                        f"Executed: {actions}",
                    )
            elif result.status == RunStatus.INTERRUPTED:
                logger.warning(
                    "agent_interrupted",
                    thread_id=thread.id,
                    steps=result.steps_taken,
                    pending_tool_calls=result.pending_tool_calls,
                )
                if adapter:
                    await adapter.send(
                        thread.id,
                        "Processing was interrupted \u2014 the agent hit its step limit.",
                    )
            elif result.status == RunStatus.ERROR:
                logger.error("agent_error", thread_id=thread.id, content=result.content)
                if adapter:
                    await adapter.send(
                        thread.id,
                        "Something went wrong processing your request.",
                    )
            elif result.status == RunStatus.AWAITING_APPROVAL:
                thread.state = ThreadState.AWAITING_APPROVAL
                thread.pending_approval = result.pending_tool_calls
                logger.info(
                    "awaiting_approval",
                    thread_id=thread.id,
                    pending=len(result.pending_tool_calls),
                )
                if adapter:
                    await adapter.send(thread.id, result.content)
        except Exception:
            logger.exception(
                "event_processing_failed", thread_id=thread.id, event_id=event.id
            )
            if adapter:
                await adapter.send(
                    thread.id,
                    "Something went wrong processing your request.",
                )
        finally:
            thread._queue.task_done()


async def _handle_approval(
    thread: Thread,
    event: Event,
    model: str,
    adapter: ChannelAdapter | None,
    approval_config: ApprovalConfig | None,
    api_base: str | None = None,
) -> None:
    """Resolve an approval event while thread is in AWAITING_APPROVAL state."""
    approved = False

    if event.type == EventType.APPROVAL:
        approved = event.data.get("approved", False)
    elif (
        event.type == EventType.MESSAGE
        and event.data.get("content", "").strip().lower() == "yes"
    ):
        approved = True

    if approved:
        logger.info("approval_granted", thread_id=thread.id)
        if thread.pending_approval:
            from .tools import execute_system_tool_call

            for tc_dict in thread.pending_approval:
                tc = _ToolCallProxy(
                    id=tc_dict["id"],
                    function=_FunctionProxy(
                        name=tc_dict["name"],
                        arguments=tc_dict["arguments"],
                    ),
                )
                tool_msg = await execute_system_tool_call(tc)
                thread.history.append(tool_msg)

        thread.pending_approval = None
        thread.state = ThreadState.ACTIVE
        if adapter:
            await adapter.send(thread.id, "Approved \u2014 actions executed.")
    else:
        logger.info("approval_rejected", thread_id=thread.id)
        thread.pending_approval = None
        thread.state = ThreadState.ACTIVE

        if event.type == EventType.APPROVAL:
            if adapter:
                await adapter.send(thread.id, "Rejected \u2014 no action was taken.")
        elif event.type == EventType.MESSAGE:
            if adapter:
                await adapter.send(
                    thread.id, "Rejected \u2014 processing your message instead."
                )
            result = await run_event(
                thread,
                event,
                model=model,
                api_base=api_base,
                approval_config=approval_config,
            )
            if result.status == RunStatus.AWAITING_APPROVAL:
                thread.state = ThreadState.AWAITING_APPROVAL
                thread.pending_approval = result.pending_tool_calls
                if adapter:
                    await adapter.send(thread.id, result.content)
            elif adapter and event.type in adapter.respond_to:
                await adapter.send(thread.id, result.content)


class ThreadManager:
    """Manages conversation threads and their event queues.

    Usage:
        manager = ThreadManager()

        # Start a new conversation — returns the generated thread ID
        thread_id = await manager.push_event(MessageEvent("Hello!"))

        # Continue an existing conversation
        await manager.push_event(MessageEvent("Follow up"), thread_id=thread_id)
    """

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        adapter: ChannelAdapter | None = None,
        approval_config: ApprovalConfig | None = None,
        api_base: str | None = None,
    ) -> None:
        self.model = model
        self.adapter = adapter
        self.approval_config = approval_config
        self.api_base = api_base
        self._threads: dict[str, Thread] = {}

    def _create_thread(self) -> Thread:
        """Create a new thread with a generated UUID and start its drain task."""
        thread_id = uuid.uuid4().hex
        thread = Thread(id=thread_id)
        thread._task = asyncio.create_task(
            _drain_queue(
                thread,
                self.model,
                adapter=self.adapter,
                approval_config=self.approval_config,
                api_base=self.api_base,
            )
        )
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
