"""
Thread management routes and webhook ingress.

Provides the ``/threads`` REST API for creating, messaging, approving, and
deleting conversation threads, plus the ``/hooks`` router for receiving
arbitrary external webhook payloads.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .events import (
    ApprovalEvent,
    ChannelType,
    CronResultEvent,
    ErrorEvent,
    MessageEvent,
    SystemAlertEvent,
)

router = APIRouter(prefix="/threads", tags=["threads"])


# --- Request/Response models ---


class MessageBody(BaseModel):
    """Free-text message from a human or external caller."""

    content: str


class CronResultBody(BaseModel):
    """Result payload pushed by an external scheduler after a job completes."""

    job_name: str
    status: str
    output: str


class ErrorBody(BaseModel):
    """Structured error report from a monitored service."""

    error: str
    context: str | None = None


class SystemAlertBody(BaseModel):
    """Infrastructure or ops alert forwarded into a thread."""

    alert: str
    severity: str = "info"


class ThreadResponse(BaseModel):
    """Standard response for all thread-mutating operations."""

    thread_id: str


class ThreadDetail(BaseModel):
    """Full thread metadata returned by detail and list endpoints."""

    id: str
    channel_type: str
    channel_ref: str | None = None
    state: str
    metadata: dict | None = None
    created_at: str
    message_count: int


# --- Routes ---


@router.post("", response_model=ThreadResponse, status_code=201)
async def create_thread_with_message(body: MessageBody, request: Request):
    """Create a new thread with an initial message.

    Primary entry point for the HTTP API — most integrations start here.
    """
    manager = request.app.state.thread_manager
    event = MessageEvent(body.content)
    thread_id = await manager.push_event(event, channel_type=ChannelType.HTTP_API)
    return ThreadResponse(thread_id=thread_id)


@router.post("/{thread_id}/message", response_model=ThreadResponse)
async def send_message(thread_id: str, body: MessageBody, request: Request):
    """Send a message to an existing thread."""
    manager = request.app.state.thread_manager
    event = MessageEvent(body.content)
    try:
        await manager.push_event(
            event, thread_id=thread_id, channel_type=ChannelType.HTTP_API
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    return ThreadResponse(thread_id=thread_id)


@router.post("/{thread_id}/cron", response_model=ThreadResponse)
async def send_cron_result(thread_id: str, body: CronResultBody, request: Request):
    """Push a cron job result to an existing thread.

    Used by external schedulers to inject job outcomes into an ongoing
    conversation so the agent can react.
    """
    manager = request.app.state.thread_manager
    event = CronResultEvent(body.job_name, body.status, body.output)
    try:
        await manager.push_event(
            event, thread_id=thread_id, channel_type=ChannelType.HTTP_API
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    return ThreadResponse(thread_id=thread_id)


@router.post("/{thread_id}/error", response_model=ThreadResponse)
async def send_error(thread_id: str, body: ErrorBody, request: Request):
    """Push an error event to an existing thread."""
    manager = request.app.state.thread_manager
    event = ErrorEvent(body.error, body.context)
    try:
        await manager.push_event(
            event, thread_id=thread_id, channel_type=ChannelType.HTTP_API
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    return ThreadResponse(thread_id=thread_id)


@router.post("/{thread_id}/alert", response_model=ThreadResponse)
async def send_system_alert(thread_id: str, body: SystemAlertBody, request: Request):
    """Push a system alert to an existing thread."""
    manager = request.app.state.thread_manager
    event = SystemAlertEvent(body.alert, body.severity)
    try:
        await manager.push_event(
            event, thread_id=thread_id, channel_type=ChannelType.HTTP_API
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    return ThreadResponse(thread_id=thread_id)


@router.post("/{thread_id}/approve", response_model=ThreadResponse)
async def approve_thread(thread_id: str, request: Request):
    """Approve pending actions on a thread.

    Resolves AWAITING_APPROVAL state in the drain queue, unblocking the
    agent's next step.
    """
    manager = request.app.state.thread_manager
    event = ApprovalEvent(approved=True)
    try:
        await manager.push_event(
            event, thread_id=thread_id, channel_type=ChannelType.HTTP_API
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    return ThreadResponse(thread_id=thread_id)


@router.post("/{thread_id}/reject", response_model=ThreadResponse)
async def reject_thread(thread_id: str, request: Request):
    """Reject pending actions on a thread.

    Resolves AWAITING_APPROVAL state in the drain queue by declining the
    proposed action.
    """
    manager = request.app.state.thread_manager
    event = ApprovalEvent(approved=False)
    try:
        await manager.push_event(
            event, thread_id=thread_id, channel_type=ChannelType.HTTP_API
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    return ThreadResponse(thread_id=thread_id)


@router.get("/{thread_id}/history")
async def get_history(thread_id: str, request: Request):
    """Return the conversation history for a thread.

    Returns in-memory history (with tool_call metadata) when the thread is
    loaded, otherwise falls back to the SQLite store.
    """
    manager = request.app.state.thread_manager
    history = await manager.get_history(thread_id)
    if not history and thread_id not in manager._threads:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    return history


class ThreadListResponse(BaseModel):
    """Response for GET /threads."""

    threads: list[ThreadDetail]


@router.get("", response_model=ThreadListResponse)
async def list_threads(request: Request):
    """List all threads with full metadata.

    Merges in-memory threads with persisted threads from the SQLite
    store, deduplicated by ID.
    """
    manager = request.app.state.thread_manager

    seen: set[str] = set()
    details: list[ThreadDetail] = []

    # In-memory threads
    for thread in manager._threads.values():
        details.append(
            ThreadDetail(
                id=thread.id,
                channel_type=thread.channel_type,
                channel_ref=thread.channel_ref,
                state=str(thread.state),
                metadata=thread.metadata or None,
                created_at=thread.created_at,
                message_count=len(thread.history),
            )
        )
        seen.add(thread.id)

    # Merge persisted threads not currently in memory
    if manager.store:
        stored = await manager.store.list_threads()
        counts = await manager.store.get_all_message_counts()
        for row in stored:
            if row["id"] not in seen:
                details.append(
                    ThreadDetail(
                        id=row["id"],
                        channel_type=row["channel_type"],
                        channel_ref=row.get("channel_ref"),
                        state=row["state"],
                        metadata=row.get("metadata"),
                        created_at=row["created_at"],
                        message_count=counts.get(row["id"], 0),
                    )
                )

    return ThreadListResponse(threads=details)


@router.get("/{thread_id}", response_model=ThreadDetail)
async def get_thread(thread_id: str, request: Request):
    """Return full metadata for a single thread.

    Checks in-memory threads first, then falls back to the SQLite store.
    """
    manager = request.app.state.thread_manager

    # In-memory first
    thread = manager._threads.get(thread_id)
    if thread:
        return ThreadDetail(
            id=thread.id,
            channel_type=thread.channel_type,
            channel_ref=thread.channel_ref,
            state=str(thread.state),
            metadata=thread.metadata or None,
            created_at=thread.created_at,
            message_count=len(thread.history),
        )

    # Fallback to store
    if manager.store:
        row = await manager.store.get_thread(thread_id)
        if row:
            msg_count = await manager.store.get_message_count(thread_id)
            return ThreadDetail(
                id=row["id"],
                channel_type=row["channel_type"],
                channel_ref=row.get("channel_ref"),
                state=row["state"],
                metadata=row.get("metadata"),
                created_at=row["created_at"],
                message_count=msg_count,
            )

    raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")


@router.delete("/{thread_id}", status_code=204)
async def delete_thread(thread_id: str, request: Request):
    """Remove a thread from the in-memory registry, cancel its drain task,
    and delete it from the persistent store."""
    manager = request.app.state.thread_manager
    if thread_id not in manager._threads:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    thread = manager._threads[thread_id]
    if thread._task:
        thread._task.cancel()
    del manager._threads[thread_id]
    if manager.store:
        await manager.store.delete_thread(thread_id)


# --- Hooks router ---
# Mounted separately from the threads router so webhook ingress has its
# own URL namespace (/hooks/{source}).

hooks_router = APIRouter(prefix="/hooks", tags=["hooks"])


class WebhookBody(BaseModel):
    payload: str
    metadata: dict | None = None


class WebhookResponse(BaseModel):
    thread_id: str


@hooks_router.post("/{source}", response_model=WebhookResponse, status_code=201)
async def webhook_ingress(source: str, body: WebhookBody, request: Request):
    """Receive a webhook from an external system and open a **new** thread.

    The payload is wrapped as a :class:`CronResultEvent`.  Unlike
    ``POST /threads/{id}/cron`` (which pushes into an existing thread),
    this always creates a fresh conversation.
    """
    manager = request.app.state.thread_manager
    event = CronResultEvent(job_name=source, status="received", output=body.payload)
    thread_id = await manager.push_event(event, channel_type=ChannelType.HTTP_API)
    return WebhookResponse(thread_id=thread_id)
