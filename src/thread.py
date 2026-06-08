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
from .events import ChannelType, Event, EventType
from .store import MessageStore


class ThreadState(StrEnum):
    # Thread is processing events normally from its queue.
    ACTIVE = auto()
    # Drain loop is blocked waiting for an APPROVAL event or a user message.
    # No other events are processed until approval is resolved or times out.
    AWAITING_APPROVAL = auto()


logger = structlog.get_logger()


@dataclass
class _FunctionProxy:
    """Bridges the dict-based pending_approval format to execute_system_tool_call.

    Pending approvals are stored as plain dicts (serialisable), but
    execute_system_tool_call expects objects with .name / .arguments attrs.
    """

    name: str
    arguments: str


@dataclass
class _ToolCallProxy:
    """Companion to _FunctionProxy — wraps id + function so
    execute_system_tool_call can read tc.id and tc.function.name.
    """

    id: str
    function: _FunctionProxy


@dataclass
class Thread:
    """A single conversation thread with its own sequential event queue.

    Each thread maintains a conversation history and a FIFO queue of events.
    Events are processed one at a time by a background drain task, ensuring
    the agent handles things sequentially within a conversation — even if
    multiple events arrive concurrently.

    ``_store`` is optional: when ``None`` (e.g. in tests), the thread works
    entirely in-memory with no SQLite persistence.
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

    #: Channel that originated this thread.
    channel_type: str = ChannelType.HTTP_API

    #: Optional external reference (e.g. Slack channel ID).
    channel_ref: str | None = None

    #: Backing persistence store (injected by ThreadManager).
    _store: MessageStore | None = field(default=None, repr=False)

    #: FIFO queue of pending events. Drained one at a time by ``_task``.
    _queue: asyncio.Queue[Event] = field(default_factory=asyncio.Queue)

    #: Background asyncio task running ``_drain_queue``. Created when the
    #: thread is first registered with a ``ThreadManager``.
    _task: asyncio.Task | None = field(default=None, repr=False)

    async def add_message(
        self,
        role: str,
        content: str,
        event_type: str | None = None,
        event_id: str | None = None,
    ) -> None:
        """Append a simple {role, content} message to history and persist.

        Tool-call messages bypass this method because they carry extra dict
        keys (tool_calls, tool_call_id) that the simple {role, content}
        format doesn't capture — those are appended directly in run_event.
        """
        self.history.append({"role": role, "content": content})
        if self._store:
            await self._store.add_message(
                thread_id=self.id,
                role=role,
                content=content,
                event_type=event_type,
                event_id=event_id,
            )


async def _drain_queue(
    thread: Thread,
    model: str,
    adapter: ChannelAdapter | None = None,
    approval_config: ApprovalConfig | None = None,
    api_base: str | None = None,
) -> None:
    """Background task that processes events sequentially for a thread.

    Implements a two-mode state machine that loops forever:
    1. AWAITING_APPROVAL — blocks on queue.get() with a timeout, then
       delegates to _handle_approval to resolve.
    2. ACTIVE — pulls the next event, runs the full agent invocation loop
       via run_event(), and dispatches the result to the adapter.

    IMPORTANT: task_done() MUST be called on every code path that calls
    queue.get(), otherwise queue.join() will deadlock callers.
    """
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
    """Resolve an approval event while thread is in AWAITING_APPROVAL state.

    Approval is granted by an explicit APPROVAL event (data.approved=True)
    or by a MESSAGE event whose content is literally "yes".  Any other
    event rejects the pending tool calls.  A rejected MESSAGE is then
    re-processed as a normal user message via run_event, which may itself
    trigger a new AWAITING_APPROVAL cycle.
    """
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
                await thread.add_message(tool_msg["role"], tool_msg["content"])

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

        # Continue an existing conversationm
        await manager.push_event(MessageEvent("Follow up"), thread_id=thread_id)
    """

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        adapter: ChannelAdapter | None = None,
        approval_config: ApprovalConfig | None = None,
        api_base: str | None = None,
        store: MessageStore | None = None,
    ) -> None:
        self.model = model
        self.adapter = adapter
        self.approval_config = approval_config
        self.api_base = api_base
        self.store = store
        self._threads: dict[str, Thread] = {}

    async def _create_thread(
        self,
        *,
        channel_type: str = ChannelType.HTTP_API,
        channel_ref: str | None = None,
    ) -> Thread:
        """Create a new thread with a generated UUID and start its drain task.

        Async because it persists the thread row to SQLite before returning.
        """
        thread_id = uuid.uuid4().hex
        thread = Thread(
            id=thread_id,
            channel_type=channel_type,
            channel_ref=channel_ref,
            _store=self.store,
        )
        if self.store:
            await self.store.create_thread(
                thread_id,
                channel_type,
                channel_ref=channel_ref,
            )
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

    async def push_event(
        self,
        event: Event,
        *,
        thread_id: str | None = None,
        channel_type: str = ChannelType.HTTP_API,
        channel_ref: str | None = None,
    ) -> str:
        """Enqueue an event for processing.

        Args:
            event: The event to process.
            thread_id: If provided, push to an existing thread.
                If None, create a new thread.
            channel_type: Origin channel type for new threads.
                Only used when creating a new thread (thread_id is None).
            channel_ref: Optional external channel reference.
                Only used when creating a new thread (thread_id is None).

        Returns:
            The thread ID (newly created or existing).

        Raises:
            KeyError: If ``thread_id`` is provided but doesn't exist.
        """
        if thread_id is None:
            thread = await self._create_thread(
                channel_type=channel_type,
                channel_ref=channel_ref,
            )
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
        """Cancel all background drain tasks.

        Does NOT close the MessageStore — that is handled separately
        (e.g. in main.py) so the store lifecycle is independent.
        """
        for thread in self._threads.values():
            if thread._task:
                thread._task.cancel()
        self._threads.clear()

    async def restore_threads(self) -> int:
        """Reload threads and their history from SQLite.

        Rebuilds in-memory Thread objects with their conversation history
        and starts a fresh drain task for each. Restored threads are ready
        to receive new events immediately.

        The restored history is the simplified {role, content} format from
        SQLite — tool_call metadata is not preserved across restarts. This
        is sufficient for conversational context but not for replaying
        mid-flight tool calls.

        Returns:
            The number of threads restored.
        """
        if not self.store:
            return 0

        stored_threads = await self.store.list_threads()
        count = 0

        for row in stored_threads:
            thread_id = row["id"]

            # Skip if already loaded (shouldn't happen, but defensive)
            if thread_id in self._threads:
                continue

            # Load message history from SQLite
            history = await self.store.get_history(thread_id)

            # Rebuild the Thread object
            thread = Thread(
                id=thread_id,
                history=history,
                channel_type=row.get("channel_type", ChannelType.HTTP_API),
                channel_ref=row.get("channel_ref"),
                _store=self.store,
            )

            # Restore metadata if present
            if row.get("metadata"):
                thread.metadata = row["metadata"]

            # Start a fresh drain task so the thread can receive new events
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
            count += 1

        if count:
            logger.info("threads_restored", count=count)

        return count
