"""
OpenAI-compatible /v1/chat/completions endpoint.

Bridges the async thread/queue architecture to a synchronous request/response
pattern so standard chat UIs (open-webui, chatbot-ui, etc.) can talk to the
harness directly.

Flow:
  1. Accept OpenAI-format messages
  2. Create or reuse a thread
  3. Push the last user message as an event
  4. Wait for the drain queue to finish processing
  5. Return the last assistant message in OpenAI response format
"""

from __future__ import annotations

import time
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .events import ChannelType, MessageEvent

router = APIRouter(prefix="/v1", tags=["openai-compat"])


# --- Request/Response models (OpenAI format) ---


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatCompletionRequest(BaseModel):
    """Incoming request body (OpenAI chat format).

    ``thread_id`` is a custom extension not in the OpenAI spec; standard
    clients should send the ``X-Thread-ID`` header instead.
    """

    model: str | None = None
    messages: list[ChatMessage]
    temperature: float | None = None
    max_tokens: int | None = None
    stream: bool = False
    thread_id: str | None = None


class ChatCompletionChoice(BaseModel):
    index: int = 0
    message: ChatMessage
    finish_reason: str = "stop"


class UsageInfo(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class ChatCompletionResponse(BaseModel):
    """Mirrors the OpenAI chat completion response shape for client compatibility."""

    id: str
    object: str = "chat.completion"
    created: int
    model: str
    choices: list[ChatCompletionChoice]
    usage: UsageInfo = UsageInfo()


# --- Endpoint ---


@router.post("/chat/completions", response_model=ChatCompletionResponse)
async def chat_completions(body: ChatCompletionRequest, request: Request):
    """OpenAI-compatible chat completions endpoint.

    Synchronous from the caller's perspective, but internally async: the
    last user message is pushed as an event, the drain queue processes it,
    and we block until the agent produces a response.

    The ``X-Thread-ID`` response header lets callers correlate follow-up
    requests to the same conversation.
    """
    manager = request.app.state.thread_manager

    # Extract the last user message
    user_messages = [m for m in body.messages if m.role == "user"]
    if not user_messages:
        return ChatCompletionResponse(
            id=f"chatcmpl-{uuid.uuid4().hex[:12]}",
            created=int(time.time()),
            model=manager.model,
            choices=[
                ChatCompletionChoice(
                    message=ChatMessage(
                        role="assistant", content="No user message provided."
                    ),
                )
            ],
        )

    last_user_msg = user_messages[-1].content
    event = MessageEvent(last_user_msg)

    # Create or reuse thread
    thread_id_from_header = request.headers.get("x-thread-id")
    thread_id = body.thread_id or thread_id_from_header
    if thread_id:
        try:
            await manager.push_event(
                event,
                thread_id=thread_id,
                channel_type=ChannelType.OPENAI_COMPAT,
            )
        except KeyError:
            # Thread not found in memory or store — create new
            thread_id = await manager.push_event(
                event,
                channel_type=ChannelType.OPENAI_COMPAT,
            )
    else:
        thread_id = await manager.push_event(
            event,
            channel_type=ChannelType.OPENAI_COMPAT,
        )

    # Wait for processing to complete
    await manager.wait_for_thread(thread_id)

    # Get the last assistant message from history
    history = await manager.get_history(thread_id)
    assistant_msgs = [m for m in history if m.get("role") == "assistant"]
    content = (
        assistant_msgs[-1]["content"] if assistant_msgs else "No response generated."
    )

    response_data = ChatCompletionResponse(
        id=f"chatcmpl-{uuid.uuid4().hex[:12]}",
        created=int(time.time()),
        model=manager.model,
        choices=[
            ChatCompletionChoice(
                message=ChatMessage(role="assistant", content=content),
            )
        ],
    )
    return JSONResponse(
        content=response_data.model_dump(),
        headers={"X-Thread-ID": thread_id},
    )


# --- Models endpoint (required by most UIs) ---


class ModelInfo(BaseModel):
    id: str
    object: str = "model"
    owned_by: str = "harness"


class ModelListResponse(BaseModel):
    object: str = "list"
    data: list[ModelInfo]


@router.get("/models", response_model=ModelListResponse)
async def list_models(request: Request):
    """Return the single model the harness selected at startup.

    This is the post-selection model, not the full copilot-api catalogue.
    Most chat UIs require this endpoint for model discovery.
    """
    manager = request.app.state.thread_manager
    return ModelListResponse(
        data=[ModelInfo(id=manager.model)],
    )
