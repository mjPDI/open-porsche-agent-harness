"""Context item management routes.

Provides the ``/context`` REST API for creating, listing, reading, and
deleting context items, plus ``/threads/{id}/context`` endpoints for
managing context attached to specific threads.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

# --- Request/Response models ---


class CreateContextBody(BaseModel):
    """Body for POST /context."""

    kind: str
    label: str
    content: str
    source: str | None = None


class ContextItemResponse(BaseModel):
    """Full context item detail."""

    id: str
    kind: str
    label: str
    content: str
    source: str | None = None
    created_at: str


class ContextItemSummary(BaseModel):
    """Context item without full content (for list views)."""

    id: str
    kind: str
    label: str
    content_length: int
    source: str | None = None
    created_at: str


class ContextListResponse(BaseModel):
    """Response for GET /context."""

    items: list[ContextItemSummary]


class ThreadContextItem(BaseModel):
    """Context item attached to a thread (includes attachment timestamp)."""

    id: str
    kind: str
    label: str
    content: str
    source: str | None = None
    created_at: str
    attached_at: str


class ThreadContextResponse(BaseModel):
    """Response for GET /threads/{thread_id}/context."""

    thread_id: str
    items: list[ThreadContextItem]


class SetThreadContextBody(BaseModel):
    """Body for PUT /threads/{thread_id}/context."""

    context_ids: list[str]


class SetThreadContextResponse(BaseModel):
    """Response for PUT /threads/{thread_id}/context."""

    thread_id: str
    context_ids: list[str]


# --- Context catalog routes ---

context_router = APIRouter(prefix="/context", tags=["context"])


@context_router.get("", response_model=ContextListResponse)
async def list_context_items(request: Request, kind: str | None = None):
    """List all context items, optionally filtered by kind."""
    store = request.app.state.store
    items = await store.list_context_items(kind=kind)
    return ContextListResponse(items=[ContextItemSummary(**item) for item in items])


@context_router.post("", response_model=ContextItemResponse, status_code=201)
async def create_context_item(body: CreateContextBody, request: Request):
    """Create a new context item."""
    store = request.app.state.store
    item_id = uuid.uuid4().hex
    item = await store.create_context_item(
        item_id=item_id,
        kind=body.kind,
        label=body.label,
        content=body.content,
        source=body.source,
    )
    return ContextItemResponse(**item)


@context_router.get("/{item_id}", response_model=ContextItemResponse)
async def get_context_item(item_id: str, request: Request):
    """Return a single context item with full content."""
    store = request.app.state.store
    item = await store.get_context_item(item_id)
    if item is None:
        raise HTTPException(
            status_code=404, detail=f"Context item '{item_id}' not found"
        )
    return ContextItemResponse(**item)


@context_router.delete("/{item_id}", status_code=204)
async def delete_context_item(item_id: str, request: Request):
    """Delete a context item."""
    store = request.app.state.store
    found = await store.delete_context_item(item_id)
    if not found:
        raise HTTPException(
            status_code=404, detail=f"Context item '{item_id}' not found"
        )


# --- Thread context attachment routes ---

thread_context_router = APIRouter(prefix="/threads", tags=["threads"])


@thread_context_router.get("/{thread_id}/context", response_model=ThreadContextResponse)
async def get_thread_context(thread_id: str, request: Request):
    """List context items attached to a thread."""
    store = request.app.state.store
    # Verify thread exists
    thread = await store.get_thread(thread_id)
    if thread is None:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    items = await store.get_thread_context(thread_id)
    return ThreadContextResponse(
        thread_id=thread_id,
        items=[ThreadContextItem(**item) for item in items],
    )


@thread_context_router.put(
    "/{thread_id}/context", response_model=SetThreadContextResponse
)
async def set_thread_context(
    thread_id: str, body: SetThreadContextBody, request: Request
):
    """Set the context items attached to a thread."""
    store = request.app.state.store
    # Verify thread exists
    thread = await store.get_thread(thread_id)
    if thread is None:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    attached = await store.set_thread_context(thread_id, body.context_ids)
    return SetThreadContextResponse(thread_id=thread_id, context_ids=attached)
