"""
Thread management routes.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .events import (
    ApprovalEvent,
    CronResultEvent,
    ErrorEvent,
    MessageEvent,
    SystemAlertEvent,
)

router = APIRouter(prefix="/threads", tags=["threads"])


# --- Request/Response models ---


class MessageBody(BaseModel):
    content: str


class CronResultBody(BaseModel):
    job_name: str
    status: str
    output: str


class ErrorBody(BaseModel):
    error: str
    context: str | None = None


class SystemAlertBody(BaseModel):
    alert: str
    severity: str = "info"


class ThreadResponse(BaseModel):
    thread_id: str


# --- Routes ---


@router.post("", response_model=ThreadResponse, status_code=201)
async def create_thread_with_message(body: MessageBody, request: Request):
    """Create a new thread with an initial message."""
    manager = request.app.state.thread_manager
    event = MessageEvent(body.content)
    thread_id = await manager.push_event(event)
    return ThreadResponse(thread_id=thread_id)


@router.post("/{thread_id}/message", response_model=ThreadResponse)
async def send_message(thread_id: str, body: MessageBody, request: Request):
    """Send a message to an existing thread."""
    manager = request.app.state.thread_manager
    event = MessageEvent(body.content)
    try:
        await manager.push_event(event, thread_id=thread_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    return ThreadResponse(thread_id=thread_id)


@router.post("/{thread_id}/cron", response_model=ThreadResponse)
async def send_cron_result(thread_id: str, body: CronResultBody, request: Request):
    """Push a cron job result to an existing thread."""
    manager = request.app.state.thread_manager
    event = CronResultEvent(body.job_name, body.status, body.output)
    try:
        await manager.push_event(event, thread_id=thread_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    return ThreadResponse(thread_id=thread_id)


@router.post("/{thread_id}/error", response_model=ThreadResponse)
async def send_error(thread_id: str, body: ErrorBody, request: Request):
    """Push an error event to an existing thread."""
    manager = request.app.state.thread_manager
    event = ErrorEvent(body.error, body.context)
    try:
        await manager.push_event(event, thread_id=thread_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    return ThreadResponse(thread_id=thread_id)


@router.post("/{thread_id}/alert", response_model=ThreadResponse)
async def send_system_alert(thread_id: str, body: SystemAlertBody, request: Request):
    """Push a system alert to an existing thread."""
    manager = request.app.state.thread_manager
    event = SystemAlertEvent(body.alert, body.severity)
    try:
        await manager.push_event(event, thread_id=thread_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    return ThreadResponse(thread_id=thread_id)


@router.post("/{thread_id}/approve", response_model=ThreadResponse)
async def approve_thread(thread_id: str, request: Request):
    """Approve pending actions on a thread."""
    manager = request.app.state.thread_manager
    if thread_id not in manager._threads:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    event = ApprovalEvent(approved=True)
    await manager.push_event(event, thread_id=thread_id)
    return ThreadResponse(thread_id=thread_id)


@router.post("/{thread_id}/reject", response_model=ThreadResponse)
async def reject_thread(thread_id: str, request: Request):
    """Reject pending actions on a thread."""
    manager = request.app.state.thread_manager
    if thread_id not in manager._threads:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    event = ApprovalEvent(approved=False)
    await manager.push_event(event, thread_id=thread_id)
    return ThreadResponse(thread_id=thread_id)


@router.get("/{thread_id}/history")
async def get_history(thread_id: str, request: Request):
    """Get the conversation history for a thread."""
    manager = request.app.state.thread_manager
    if thread_id not in manager._threads:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    return manager.get_history(thread_id)


@router.get("")
async def list_threads(request: Request):
    """List all active thread IDs."""
    manager = request.app.state.thread_manager
    return {"threads": list(manager._threads.keys())}


@router.delete("/{thread_id}", status_code=204)
async def delete_thread(thread_id: str, request: Request):
    """Delete a thread and cancel its background task."""
    manager = request.app.state.thread_manager
    if thread_id not in manager._threads:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    thread = manager._threads[thread_id]
    if thread._task:
        thread._task.cancel()
    del manager._threads[thread_id]


# --- Hooks router ---

hooks_router = APIRouter(prefix="/hooks", tags=["hooks"])


class WebhookBody(BaseModel):
    payload: str
    metadata: dict | None = None


class WebhookResponse(BaseModel):
    thread_id: str


@hooks_router.post("/{source}", response_model=WebhookResponse, status_code=201)
async def webhook_ingress(source: str, body: WebhookBody, request: Request):
    """Receive a webhook from an external system."""
    manager = request.app.state.thread_manager
    event = CronResultEvent(job_name=source, status="received", output=body.payload)
    thread_id = await manager.push_event(event)
    return WebhookResponse(thread_id=thread_id)
