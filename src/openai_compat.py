"""
OpenAI-compatible /v1/chat/completions endpoint.

Operates in two modes:

**Stateless (default):** Calls the LLM directly with the messages provided
and returns the response.  No thread is created, no history is persisted.
This is the right mode for chat UIs like Open WebUI that manage their own
conversation history and replay the full message list on every request.

**Threaded (opt-in via headers):**
  - ``X-Thread-Create: true`` — create a new persistent thread, returns
    the thread ID in the ``X-Thread-ID`` response header.
  - ``X-Thread-ID: <id>`` — push the message into an existing thread,
    which has its own history, MCP tools, and skill state.

Threaded mode is for programmatic clients that want harness-managed
conversation state, MCP tool access, and skill routing.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any, cast

import litellm
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from litellm import ModelResponse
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


# --- Stateless LLM pass-through ---


async def _stateless_completion(
    messages: list[ChatMessage],
    model: str,
    api_base: str | None,
) -> str:
    """Call the LLM directly with the provided messages.  No thread, no tools, no persistence."""
    llm_messages = [{"role": m.role, "content": m.content} for m in messages]

    kwargs: dict[str, Any] = {"model": model, "messages": llm_messages}
    if api_base:
        kwargs["api_base"] = api_base
        kwargs["api_key"] = "copilot"
        if not kwargs["model"].startswith("openai/"):
            kwargs["model"] = f"openai/{kwargs['model']}"

    response = cast(ModelResponse, await litellm.acompletion(**kwargs))
    return response.choices[0].message.content or ""


# --- Endpoint ---


@router.post("/chat/completions", response_model=ChatCompletionResponse)
async def chat_completions(body: ChatCompletionRequest, request: Request):
    """OpenAI-compatible chat completions endpoint.

    **Stateless by default** — calls the LLM directly and returns the
    response.  No thread is created, no history is persisted.  This is
    the right mode for chat UIs that manage their own conversation state.

    **Threaded (opt-in):**
      - Send ``X-Thread-Create: true`` to create a new persistent thread.
        The response includes ``X-Thread-ID`` for follow-up requests.
      - Send ``X-Thread-ID: <id>`` to continue an existing thread.
        The thread has its own history, MCP tools, and skill state.
    """
    manager = request.app.state.thread_manager

    # Determine mode from headers
    thread_id = body.thread_id or request.headers.get("x-thread-id")
    create_thread = request.headers.get("x-thread-create", "").lower() in (
        "true",
        "1",
        "yes",
    )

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

    # --- Threaded mode: create or continue a persistent thread ---
    if thread_id or create_thread:
        last_user_msg = user_messages[-1].content
        event = MessageEvent(last_user_msg)

        if thread_id:
            try:
                await manager.push_event(
                    event,
                    thread_id=thread_id,
                    channel_type=ChannelType.OPENAI_COMPAT,
                )
            except KeyError:
                # Thread not found — create new
                thread_id = await manager.push_event(
                    event,
                    channel_type=ChannelType.OPENAI_COMPAT,
                )
        else:
            thread_id = await manager.push_event(
                event,
                channel_type=ChannelType.OPENAI_COMPAT,
            )

        await manager.wait_for_thread(thread_id)

        history = await manager.get_history(thread_id)
        assistant_msgs = [m for m in history if m.get("role") == "assistant"]
        content = (
            assistant_msgs[-1]["content"]
            if assistant_msgs
            else "No response generated."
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

    # --- Stateless mode: direct LLM pass-through, no thread ---
    content = await _stateless_completion(
        body.messages,
        manager.model,
        manager.api_base,
    )

    return ChatCompletionResponse(
        id=f"chatcmpl-{uuid.uuid4().hex[:12]}",
        created=int(time.time()),
        model=manager.model,
        choices=[
            ChatCompletionChoice(
                message=ChatMessage(role="assistant", content=content),
            )
        ],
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
