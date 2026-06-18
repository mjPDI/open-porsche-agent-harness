from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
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

    #: When the thread was created (ISO-8601 UTC).
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    #: MCP servers attached to this thread (by name from config).
    mcp_servers: list[str] = field(default_factory=list)

    #: Backing persistence store (injected by ThreadManager).
    _store: MessageStore | None = field(default=None, repr=False)

    #: FIFO queue of pending events. Drained one at a time by ``_task``.
    _queue: asyncio.Queue[Event] = field(default_factory=asyncio.Queue)

    #: Background asyncio task running ``_drain_queue``. Created when the
    #: thread is first registered with a ``ThreadManager``.
    _task: asyncio.Task | None = field(default=None, repr=False)

    #: Connected SSE subscribers. Each gets a bounded queue of events.
    _subscribers: list[asyncio.Queue] = field(default_factory=list)

    def subscribe(self) -> asyncio.Queue:
        """Create a new subscriber queue and register it. Returns the queue for the SSE endpoint to consume."""
        q: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._subscribers.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        """Remove a subscriber queue. Safe to call if already removed."""
        try:
            self._subscribers.remove(q)
        except ValueError:
            pass

    async def emit(self, event_type: str, data: Any = None) -> None:
        """Push an event to all subscribers. Drops the event for any subscriber whose queue is full (backpressure)."""
        event = {"type": event_type, "data": data}
        for q in self._subscribers:
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass  # slow client — they'll need to reconnect

    async def add_message(
        self,
        role: str,
        content: str,
        event_type: str | None = None,
        event_id: str | None = None,
        context_ids: list[str] | None = None,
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
                context_ids=context_ids,
            )
        # Notify SSE subscribers when a user message arrives so the
        # frontend can display it immediately without polling.
        if role == "user" and self._subscribers:
            emit_data: dict = {"content": content}
            if context_ids and self._store:
                context_meta = []
                for cid in context_ids:
                    item = await self._store.get_context_item(cid)
                    if item:
                        context_meta.append(
                            {
                                "id": item["id"],
                                "kind": item["kind"],
                                "label": item["label"],
                            }
                        )
                if context_meta:
                    emit_data["context"] = context_meta
            await self.emit("user_message", emit_data)


def _adapter_for(
    thread: Thread, adapter: ChannelAdapter | None
) -> ChannelAdapter | None:
    """Return *adapter* only if it owns this thread's channel type, else None."""
    if adapter is None:
        return None
    return adapter if thread.channel_type == adapter.channel_type else None


async def _drain_queue(
    thread: Thread,
    model: str,
    adapter: ChannelAdapter | None = None,
    approval_config: ApprovalConfig | None = None,
    api_base: str | None = None,
    mcp_registry: Any = None,
    skill_loader: Any = None,
    store: Any = None,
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
    # Resolve once: only dispatch to the adapter if this thread belongs to it.
    out = _adapter_for(thread, adapter)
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
                if out:
                    await out.send(
                        thread.id,
                        "Approval timed out \u2014 no action was taken.",
                    )
                continue

            # Resolve approval
            await _handle_approval(
                thread,
                event,
                model,
                out,
                approval_config,
                api_base,
                mcp_registry=mcp_registry,
                store=store,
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
            # Check if a skill is active and build skill-aware prompts
            system_prompt_override = None
            pre_user_content = None
            if skill_loader:
                from .skills import build_skill_prompt, get_workflow_state

                prompt_result = build_skill_prompt(thread, skill_loader)
                if prompt_result is not None:
                    system_prompt_override, pre_user_content = prompt_result

            # Inject per-message context items into the prompt (ephemeral, not persisted as a message)
            context_ids = event.data.get("context_ids") if event.data else None
            if store and context_ids:
                context_items = []
                for cid in context_ids:
                    item = await store.get_context_item(cid)
                    if item:
                        context_items.append(item)
                if context_items:
                    context_block = "\n\n## Attached Context\n\n"
                    for ctx in context_items:
                        context_block += f"### {ctx['label']} ({ctx['kind']})\n\n{ctx['content']}\n\n---\n\n"
                    if pre_user_content:
                        pre_user_content = context_block + pre_user_content
                    else:
                        pre_user_content = context_block

            result = await run_event(
                thread,
                event,
                model=model,
                api_base=api_base,
                approval_config=approval_config,
                mcp_registry=mcp_registry,
                system_prompt_override=system_prompt_override,
                pre_user_content=pre_user_content,
                store=store,  # enables built-in tools to access context store
            )
            if result.status == RunStatus.COMPLETED:
                # If a skill is active, update stage history with the result
                if skill_loader:
                    from .skills import (
                        _now_iso,
                        _persist_metadata,
                        _truncate,
                        get_workflow_state,
                    )

                    wf_state = get_workflow_state(thread)
                    if wf_state and wf_state.stage_history:
                        # Mark the current stage entry as at_gate or completed
                        current_entry = wf_state.stage_history[-1]
                        if current_entry.status == "running":
                            # Check if the current stage has a gate
                            skill_def = skill_loader.get_skill(wf_state.skill)
                            has_gate = False
                            stage_def = {}
                            gate = []
                            if skill_def and skill_def.stages_config:
                                stages = skill_def.stages_config.get("stages", {})
                                stage_def = stages.get(wf_state.stage, {})
                                gate = stage_def.get("gate", [])
                                has_gate = bool(gate)

                            current_entry.summary = _truncate(result.content)
                            if has_gate:
                                current_entry.status = "at_gate"
                            else:
                                current_entry.status = "completed"
                                current_entry.completed_at = _now_iso()
                            # Persist updated state
                            from .skills import set_workflow_state

                            set_workflow_state(thread, wf_state)
                            await _persist_metadata(thread)

                            # Emit SSE workflow events
                            if has_gate:
                                await thread.emit(
                                    "gate_reached",
                                    {
                                        "stage": wf_state.stage,
                                        "index": len(wf_state.stage_history) - 1,
                                        "gate": {
                                            "prompt": stage_def.get(
                                                "gate_prompt",
                                                f"Stage '{wf_state.stage}' is ready for review",
                                            ),
                                            "options": [
                                                {
                                                    "label": o.get("label", ""),
                                                    "value": o.get("label", ""),
                                                    "next": o.get("next", ""),
                                                    "requires_input": o.get(
                                                        "requires_input", False
                                                    ),
                                                }
                                                for o in gate
                                            ],
                                        },
                                    },
                                )
                            else:
                                await thread.emit(
                                    "stage_completed",
                                    {
                                        "stage": wf_state.stage,
                                        "index": len(wf_state.stage_history) - 1,
                                        "summary": current_entry.summary or "",
                                    },
                                )

                logger.info(
                    "event_completed",
                    thread_id=thread.id,
                    event_id=event.id,
                    event_type=event.type,
                    steps=result.steps_taken,
                )
                if out and event.type in out.respond_to:
                    await out.send(thread.id, result.content)
                # Notify for any notify-level tool calls
                if out and result.notify_actions:
                    actions = ", ".join(result.notify_actions)
                    await out.send(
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
                await thread.emit(
                    "error",
                    {
                        "message": "Processing was interrupted \u2014 the agent hit its step limit.",
                    },
                )
                await thread.emit("status", {"state": "idle"})
                await thread.emit("done", {})
                if out:
                    await out.send(
                        thread.id,
                        "Processing was interrupted \u2014 the agent hit its step limit.",
                    )
            elif result.status == RunStatus.ERROR:
                logger.error("agent_error", thread_id=thread.id, content=result.content)
                await thread.emit(
                    "error",
                    {
                        "message": "Something went wrong processing your request.",
                    },
                )
                await thread.emit("status", {"state": "idle"})
                await thread.emit("done", {})
                if out:
                    await out.send(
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
                await thread.emit(
                    "approval_required",
                    {
                        "message": result.content,
                        "pending_count": len(result.pending_tool_calls),
                    },
                )
                await thread.emit("status", {"state": "idle"})
                if out:
                    await out.send(thread.id, result.content)
        except Exception:
            logger.exception(
                "event_processing_failed", thread_id=thread.id, event_id=event.id
            )
            await thread.emit(
                "error",
                {
                    "message": "Something went wrong processing your request.",
                },
            )
            await thread.emit("status", {"state": "idle"})
            await thread.emit("done", {})
            if out:
                await out.send(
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
    mcp_registry: Any = None,
    store: Any = None,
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
                # Build context for tools that need runtime state
                tool_context = (
                    {"store": store, "thread_id": thread.id} if store else None
                )
                tool_msg = await execute_system_tool_call(tc, context=tool_context)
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
                mcp_registry=mcp_registry,
                store=store,  # enables built-in tools to access context store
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
        mcp_registry: Any = None,
        skill_loader: Any = None,
    ) -> None:
        self.model = model
        self.adapter = adapter
        self.approval_config = approval_config
        self.api_base = api_base
        self.store = store
        self.mcp_registry: Any = mcp_registry
        self.skill_loader: Any = skill_loader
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
                mcp_registry=self.mcp_registry,
                skill_loader=self.skill_loader,
                store=self.store,
            )
        )
        self._threads[thread_id] = thread
        logger.info("thread_created", thread_id=thread_id)
        return thread

    async def _load_thread(self, thread_id: str) -> Thread | None:
        """Lazily load a thread from SQLite into memory.

        Returns the hydrated Thread (with history and a running drain task),
        or None if the thread doesn't exist in the store.
        """
        if not self.store:
            return None

        row = await self.store.get_thread(thread_id)
        if row is None:
            return None

        history = await self.store.get_history(thread_id)
        thread = Thread(
            id=thread_id,
            history=history,
            channel_type=row.get("channel_type", ChannelType.HTTP_API),
            channel_ref=row.get("channel_ref"),
            created_at=row.get("created_at", datetime.now(timezone.utc).isoformat()),
            _store=self.store,
        )
        if row.get("metadata") and isinstance(row["metadata"], dict):
            thread.metadata = row["metadata"]
            if "mcp_servers" in row["metadata"]:
                thread.mcp_servers = row["metadata"]["mcp_servers"]

        thread._task = asyncio.create_task(
            _drain_queue(
                thread,
                self.model,
                adapter=self.adapter,
                approval_config=self.approval_config,
                api_base=self.api_base,
                mcp_registry=self.mcp_registry,
                skill_loader=self.skill_loader,
                store=self.store,
            )
        )
        self._threads[thread_id] = thread
        logger.info("thread_loaded", thread_id=thread_id)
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
            KeyError: If ``thread_id`` is provided but doesn't exist
                in memory or in the store.
        """
        if thread_id is None:
            thread = await self._create_thread(
                channel_type=channel_type,
                channel_ref=channel_ref,
            )
        else:
            thread = self._threads.get(thread_id)
            if thread is None:
                thread = await self._load_thread(thread_id)
            if thread is None:
                raise KeyError(f"Thread '{thread_id}' not found")

        await thread._queue.put(event)
        return thread.id

    async def wait_for_thread(self, thread_id: str) -> None:
        """Wait until all queued events on a thread are processed."""
        if thread_id in self._threads:
            await self._threads[thread_id]._queue.join()

    async def get_history(self, thread_id: str) -> list[dict[str, Any]]:
        """Return the conversation history for a thread.

        Checks in-memory threads first (includes tool_call metadata).
        Falls back to SQLite for threads not currently loaded — this
        avoids hydrating a full Thread just to read history.
        """
        if thread_id in self._threads:
            return self._threads[thread_id].history
        if self.store:
            return await self.store.get_history(thread_id)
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
