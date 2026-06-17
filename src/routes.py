"""
Thread management routes and webhook ingress.

Provides the ``/threads`` REST API for creating, messaging, approving, and
deleting conversation threads, plus the ``/hooks`` router for receiving
arbitrary external webhook payloads.  Also exposes workflow-related
endpoints for inspecting stage state, responding to gates, and
activating/deactivating skills on threads.
"""

from __future__ import annotations

import re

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
from .skills import (
    StageHistoryEntry,
    activate_skill,
    advance_stage,
    clear_workflow_state,
    derive_happy_path,
    get_workflow_state,
    is_skill_active,
)

router = APIRouter(prefix="/threads", tags=["threads"])


# --- Request/Response models ---


class MessageBody(BaseModel):
    """Free-text message from a human or external caller."""

    content: str
    context_ids: list[str] | None = None


class CreateThreadBody(BaseModel):
    """Body for POST /threads — creates a thread with an initial message
    and optional skill activation."""

    content: str
    skill: str | None = None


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


class GateBody(BaseModel):
    """Gate response payload submitted by the UI or an API caller."""

    option: str
    message: str | None = None


class SkillActivateBody(BaseModel):
    """Body for POST /threads/{thread_id}/skill."""

    skill: str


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


# --- Workflow response models ---


class GateOption(BaseModel):
    """A single option presented at a workflow gate."""

    label: str
    value: str
    next: str
    requires_input: bool = False


class GateInfo(BaseModel):
    """Gate details attached to a stage that is awaiting user action."""

    prompt: str
    options: list[GateOption]


class StageDetail(BaseModel):
    """One stage in the linearised workflow progress list."""

    name: str
    status: str
    started_at: str | None = None
    completed_at: str | None = None
    summary: str | None = None
    gate: GateInfo | None = None


class WorkflowResponse(BaseModel):
    """Response shape for ``GET /threads/{id}/workflow``."""

    active: bool
    skill: str | None = None
    stage: str | None = None
    stage_index: int | None = None
    started_at: str | None = None
    stages: list[StageDetail] = []


class SkillCancelledResponse(BaseModel):
    """Response for ``DELETE /threads/{id}/skill``."""

    thread_id: str
    cancelled: bool


# --- Routes ---


@router.post("", response_model=ThreadResponse, status_code=201)
async def create_thread_with_message(body: CreateThreadBody, request: Request):
    """Create a new thread with an initial message.

    Primary entry point for the HTTP API — most integrations start here.
    If ``skill`` is provided the skill is activated on the new thread and
    a synthetic event kicks off the first stage.
    """
    manager = request.app.state.thread_manager
    event = MessageEvent(body.content)
    thread_id = await manager.push_event(event, channel_type=ChannelType.HTTP_API)

    if body.skill is not None:
        skill_loader = request.app.state.skill_loader
        thread = manager._threads[thread_id]
        try:
            await activate_skill(thread, body.skill, skill_loader)
        except ValueError:
            raise HTTPException(
                status_code=404,
                detail=f"Skill '{body.skill}' not found",
            )
        # Enqueue a synthetic event to trigger the first stage
        trigger_event = MessageEvent(f"Skill activated: {body.skill}")
        await manager.push_event(
            trigger_event,
            thread_id=thread_id,
            channel_type=ChannelType.HTTP_API,
        )

    return ThreadResponse(thread_id=thread_id)


@router.post("/{thread_id}/message", response_model=ThreadResponse)
async def send_message(thread_id: str, body: MessageBody, request: Request):
    """Send a message to an existing thread."""
    manager = request.app.state.thread_manager
    event = MessageEvent(body.content, context_ids=body.context_ids)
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


# --- Workflow / Skill endpoints ---


def _requires_input(label: str) -> bool:
    """Heuristic: does this gate option expect free-text input?"""
    lowered = label.lower()
    return bool(re.search(r"modify|edit|change|✏️", lowered))


def _derive_gate_value(gate_entry: dict) -> str:
    """Derive a machine-readable value for a gate option.

    Uses the ``next`` field from stages.yaml as the value since it is
    already a unique, machine-readable identifier.
    """
    return gate_entry.get("next", "")


async def _get_thread_or_404(request: Request, thread_id: str):
    """Return the in-memory Thread, loading from the store if needed."""
    manager = request.app.state.thread_manager
    thread = manager._threads.get(thread_id)
    if thread is None:
        thread = await manager._load_thread(thread_id)
    if thread is None:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")
    return thread


def _build_workflow_response(thread, skill_loader, workflow_state) -> WorkflowResponse:
    """Assemble a :class:`WorkflowResponse` from runtime workflow state."""
    if workflow_state is None:
        return WorkflowResponse(active=False)

    skill_name = workflow_state.skill
    current_stage = workflow_state.stage
    started_at = workflow_state.workflow_started_at

    # Load the stages config from the skill
    skill_data = skill_loader.get_skill(skill_name)
    stages_config = (skill_data.stages_config if skill_data else None) or {}

    # Derive the linear happy path
    happy_path = derive_happy_path(stages_config)

    # The individual stage definitions live under the "stages" key.
    stages_defs = stages_config.get("stages", {})

    # Build a lookup of completed/in-progress stages from history
    history_map: dict[str, StageHistoryEntry] = {}
    for entry in workflow_state.stage_history:
        history_map[entry.name] = entry

    stage_details: list[StageDetail] = []
    current_index: int | None = None

    for idx, stage_name in enumerate(happy_path):
        history_entry = history_map.get(stage_name)
        stage_cfg = stages_defs.get(stage_name, {})

        # Determine status
        if history_entry is not None:
            status = history_entry.status
            s_started = history_entry.started_at
            s_completed = history_entry.completed_at
            s_summary = history_entry.summary
        else:
            status = "pending"
            s_started = None
            s_completed = None
            s_summary = None

        # Gate info — only include for the *current* stage when at_gate
        gate_info: GateInfo | None = None
        if stage_name == current_stage and status == "at_gate":
            gate_entries = stage_cfg.get("gate", [])
            if gate_entries:
                options = []
                for entry in gate_entries:
                    options.append(
                        GateOption(
                            label=entry.get("label", ""),
                            value=_derive_gate_value(entry),
                            next=entry.get("next", ""),
                            requires_input=_requires_input(entry.get("label", "")),
                        )
                    )
                # Build prompt from the stage directive (first line of the
                # gate presentation) — fallback to a generic prompt.
                prompt = stage_cfg.get("prompt", "Choose an option to continue.")
                gate_info = GateInfo(prompt=prompt, options=options)

        if stage_name == current_stage:
            current_index = idx

        stage_details.append(
            StageDetail(
                name=stage_name,
                status=status,
                started_at=s_started,
                completed_at=s_completed,
                summary=s_summary,
                gate=gate_info,
            )
        )

    return WorkflowResponse(
        active=True,
        skill=skill_name,
        stage=current_stage,
        stage_index=current_index,
        started_at=started_at,
        stages=stage_details,
    )


@router.get("/{thread_id}/workflow", response_model=WorkflowResponse)
async def get_workflow(thread_id: str, request: Request):
    """Return the current workflow state for a thread.

    When a skill is active the response includes the linearised stage list,
    per-stage status, timestamps, and any gate awaiting user action.
    """
    thread = await _get_thread_or_404(request, thread_id)
    skill_loader = request.app.state.skill_loader
    ws = get_workflow_state(thread)
    return _build_workflow_response(thread, skill_loader, ws)


@router.post("/{thread_id}/gate", response_model=WorkflowResponse)
async def respond_to_gate(thread_id: str, body: GateBody, request: Request):
    """Submit a gate response to advance the workflow.

    The ``option`` value corresponds to the ``value`` field of a gate
    option (which equals the target stage's ``next`` key in stages.yaml).
    """
    thread = await _get_thread_or_404(request, thread_id)
    skill_loader = request.app.state.skill_loader
    manager = request.app.state.thread_manager

    if not is_skill_active(thread):
        raise HTTPException(status_code=400, detail="No skill is active on this thread")

    # Verify the current stage has a gate
    ws = get_workflow_state(thread)
    if ws is None:
        raise HTTPException(status_code=400, detail="No skill is active on this thread")

    skill_data = skill_loader.get_skill(ws.skill)
    stages_config = (skill_data.stages_config if skill_data else None) or {}
    stages = stages_config.get("stages", {})
    current_cfg = stages.get(ws.stage, {})
    gate_entries = current_cfg.get("gate", [])
    if not gate_entries:
        raise HTTPException(
            status_code=400,
            detail=f"Stage '{ws.stage}' does not have a gate (stage is still running)",
        )

    try:
        result = await advance_stage(thread, body.option, body.message, skill_loader)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if result != "done":
        # Enqueue a synthetic event to trigger the next stage
        content = body.message if body.message else f"Gate response: {body.option}"
        trigger = MessageEvent(content)
        await manager.push_event(
            trigger, thread_id=thread_id, channel_type=ChannelType.HTTP_API
        )

    # Return the (possibly updated) workflow state
    updated_ws = get_workflow_state(thread)
    return _build_workflow_response(thread, skill_loader, updated_ws)


@router.post("/{thread_id}/skill", response_model=WorkflowResponse, status_code=201)
async def activate_skill_on_thread(
    thread_id: str, body: SkillActivateBody, request: Request
):
    """Activate a skill on an existing thread."""
    thread = await _get_thread_or_404(request, thread_id)
    skill_loader = request.app.state.skill_loader
    manager = request.app.state.thread_manager

    try:
        ws = await activate_skill(thread, body.skill, skill_loader)
    except ValueError:
        raise HTTPException(status_code=404, detail=f"Skill '{body.skill}' not found")
    except RuntimeError:
        raise HTTPException(
            status_code=409,
            detail="A skill is already active on this thread",
        )

    # Enqueue a synthetic event to trigger the first stage
    trigger = MessageEvent(f"Skill activated: {body.skill}")
    await manager.push_event(
        trigger, thread_id=thread_id, channel_type=ChannelType.HTTP_API
    )

    return _build_workflow_response(thread, skill_loader, ws)


@router.delete(
    "/{thread_id}/skill",
    response_model=SkillCancelledResponse,
)
async def deactivate_skill_on_thread(thread_id: str, request: Request):
    """Cancel/deactivate the active skill on a thread."""
    thread = await _get_thread_or_404(request, thread_id)

    if not is_skill_active(thread):
        raise HTTPException(status_code=400, detail="No skill is active on this thread")

    clear_workflow_state(thread)

    # Persist metadata
    manager = request.app.state.thread_manager
    if manager.store:
        await manager.store.update_thread_metadata(thread.id, thread.metadata)

    return SkillCancelledResponse(thread_id=thread_id, cancelled=True)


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
