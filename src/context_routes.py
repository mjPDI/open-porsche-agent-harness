"""Context item management routes.

Provides the ``/context`` REST API for creating, listing, reading, and
deleting context items, plus ``/threads/{id}/context`` endpoints for
managing context attached to specific threads.  Also includes group
management (``/context/groups``) and full-text search
(``/context/search``).
"""

from __future__ import annotations

import uuid
from typing import Literal

import structlog
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from src.store import _UNSET

log = structlog.get_logger()


# ---------------------------------------------------------------------------
# Valid context kinds (mirrors store.VALID_CONTEXT_KINDS)
# ---------------------------------------------------------------------------

CONTEXT_KIND = Literal[
    "transcript", "jira_ticket", "confluence_page", "text", "skill_output"
]


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------


class CreateContextBody(BaseModel):
    """Body for POST /context."""

    kind: CONTEXT_KIND
    label: str
    content: str
    source: str | None = None
    group_id: str | None = None


class UpdateContextBody(BaseModel):
    """Body for PUT /context/{item_id}.

    Uses Pydantic's ``model_fields_set`` to distinguish between 'field
    absent' and 'field explicitly set to null' for ``group_id``.
    """

    label: str | None = None
    group_id: str | None = None


class ContextItemResponse(BaseModel):
    """Full context item detail."""

    id: str
    kind: str
    label: str
    content: str
    group_id: str | None = None
    source: str | None = None
    created_at: str


class ContextItemSummary(BaseModel):
    """Context item without full content (for list views)."""

    id: str
    kind: str
    label: str
    content_length: int
    group_id: str | None = None
    group_name: str | None = None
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


# --- Group models ---


class CreateGroupBody(BaseModel):
    """Body for POST /context/groups."""

    name: str
    description: str | None = None


class UpdateGroupBody(BaseModel):
    """Body for PUT /context/groups/{group_id}."""

    name: str | None = None
    description: str | None = None


class ContextGroupSummary(BaseModel):
    """Context group with item count (for list views)."""

    id: str | None
    name: str
    description: str | None
    item_count: int
    created_at: str | None
    updated_at: str | None


class ContextGroupDetail(BaseModel):
    """Context group with full item list."""

    id: str
    name: str
    description: str | None
    items: list[ContextItemSummary]
    created_at: str
    updated_at: str


class GroupListResponse(BaseModel):
    """Response for GET /context/groups."""

    groups: list[ContextGroupSummary]


# --- Search models ---


class SearchResult(BaseModel):
    """A single search result with snippet."""

    id: str
    kind: str
    label: str
    group_name: str | None
    content_length: int
    snippet: str
    created_at: str


class SearchResponse(BaseModel):
    """Response for GET /context/search."""

    results: list[SearchResult]
    total: int


# ---------------------------------------------------------------------------
# Context catalog routes
# ---------------------------------------------------------------------------

context_router = APIRouter(prefix="/context", tags=["context"])


# --- List / Create at root level (no path variable) ---


@context_router.get("", response_model=ContextListResponse)
async def list_context_items(
    request: Request,
    kind: str | None = None,
    group_id: str | None = None,
):
    """List all context items, optionally filtered by kind and/or group.

    Pass ``group_id=__none__`` to filter for ungrouped (Uncategorized) items only.
    """
    store = request.app.state.store
    kwargs: dict = {}
    if kind is not None:
        kwargs["kind"] = kind
    if group_id is not None:
        # Special sentinel: "__none__" means filter for items with no group
        kwargs["group_id"] = None if group_id == "__none__" else group_id
    items = await store.list_context_items(**kwargs)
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
        group_id=body.group_id,
    )
    log.info("context_item.created", item_id=item_id, kind=body.kind)
    return ContextItemResponse(**item)


# --- Group routes (MUST come before /{item_id} to avoid path conflict) ---


@context_router.get("/groups", response_model=GroupListResponse)
async def list_groups(request: Request):
    """List all context groups with item counts."""
    store = request.app.state.store
    groups = await store.list_context_groups()
    return GroupListResponse(
        groups=[ContextGroupSummary(**g) for g in groups],
    )


@context_router.post("/groups", response_model=ContextGroupSummary, status_code=201)
async def create_group(body: CreateGroupBody, request: Request):
    """Create a new context group."""
    store = request.app.state.store
    group_id = uuid.uuid4().hex
    group = await store.create_context_group(
        group_id=group_id,
        name=body.name,
        description=body.description,
    )
    log.info("context_group.created", group_id=group_id, name=body.name)
    # create_context_group doesn't return item_count, but a new group has 0
    return ContextGroupSummary(**group, item_count=0)


@context_router.get("/groups/{group_id}", response_model=ContextGroupDetail)
async def get_group(group_id: str, request: Request):
    """Return a context group with its full item list."""
    store = request.app.state.store
    group = await store.get_context_group(group_id)
    if group is None:
        raise HTTPException(
            status_code=404, detail=f"Context group '{group_id}' not found"
        )
    items = await store.list_context_items(group_id=group_id)
    return ContextGroupDetail(
        id=group["id"],
        name=group["name"],
        description=group["description"],
        items=[ContextItemSummary(**item) for item in items],
        created_at=group["created_at"],
        updated_at=group["updated_at"],
    )


@context_router.put("/groups/{group_id}", response_model=ContextGroupSummary)
async def update_group(group_id: str, body: UpdateGroupBody, request: Request):
    """Update a context group's name and/or description."""
    store = request.app.state.store
    updated = await store.update_context_group(
        group_id=group_id,
        name=body.name,
        description=body.description,
    )
    if updated is None:
        raise HTTPException(
            status_code=404, detail=f"Context group '{group_id}' not found"
        )
    log.info("context_group.updated", group_id=group_id)
    return ContextGroupSummary(**updated)


@context_router.delete("/groups/{group_id}", status_code=204)
async def delete_group(group_id: str, request: Request):
    """Delete a context group. Orphaned items become uncategorized."""
    store = request.app.state.store
    found = await store.delete_context_group(group_id)
    if not found:
        raise HTTPException(
            status_code=404, detail=f"Context group '{group_id}' not found"
        )
    log.info("context_group.deleted", group_id=group_id)


# --- Search route (MUST come before /{item_id} to avoid path conflict) ---


@context_router.get("/search", response_model=SearchResponse)
async def search_context(
    request: Request,
    q: str | None = None,
    kind: str | None = None,
    group_id: str | None = None,
    after: str | None = None,
    before: str | None = None,
    limit: int = 10,
):
    """Search context items using full-text search and structured filters."""
    store = request.app.state.store
    results, total = await store.search_context_items(
        query=q,
        kind=kind,
        group_id=group_id,
        created_after=after,
        created_before=before,
        limit=limit,
    )
    return SearchResponse(
        results=[SearchResult(**r) for r in results],
        total=total,
    )


# --- Single-item routes (after /groups and /search) ---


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


@context_router.put("/{item_id}", response_model=ContextItemResponse)
async def update_context_item(item_id: str, body: UpdateContextBody, request: Request):
    """Update a context item's label and/or group assignment.

    Uses ``model_fields_set`` to distinguish between the caller omitting
    ``group_id`` (leave unchanged) and explicitly sending ``null`` (move
    to Uncategorized).
    """
    store = request.app.state.store

    kwargs: dict = {}
    if body.label is not None:
        kwargs["label"] = body.label
    if "group_id" in body.model_fields_set:
        kwargs["group_id"] = body.group_id
    else:
        kwargs["group_id"] = _UNSET

    updated = await store.update_context_item(item_id, **kwargs)
    if updated is None:
        raise HTTPException(
            status_code=404, detail=f"Context item '{item_id}' not found"
        )
    log.info("context_item.updated", item_id=item_id)
    return ContextItemResponse(**updated)


@context_router.delete("/{item_id}", status_code=204)
async def delete_context_item(item_id: str, request: Request):
    """Delete a context item."""
    store = request.app.state.store
    found = await store.delete_context_item(item_id)
    if not found:
        raise HTTPException(
            status_code=404, detail=f"Context item '{item_id}' not found"
        )
    log.info("context_item.deleted", item_id=item_id)


# ---------------------------------------------------------------------------
# Thread context attachment routes
# ---------------------------------------------------------------------------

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
