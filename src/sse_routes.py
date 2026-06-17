"""
SSE streaming endpoint for real-time thread event delivery.

Clients connect to GET /threads/{thread_id}/stream and receive a continuous
stream of Server-Sent Events as the agent processes messages, calls tools,
and produces responses.

Event types:
    status          → {"state": "thinking" | "tool_calling" | "idle"}
    assistant_delta → {"content": "..."}  (incremental text)
    assistant_done  → {}  (signals streaming is complete; content was in deltas)
    tool_start      → {"id": "...", "name": "..."}
    tool_end        → {"id": "...", "name": "...", "success": true}
    gate            → {"prompt": "...", "options": [...]}
    done            → {}  (event fully processed)
    error           → {"message": "..."}
"""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

router = APIRouter(tags=["sse"])


@router.get("/{thread_id}/stream")
async def stream_thread(thread_id: str, request: Request):
    """Subscribe to real-time events for a thread via Server-Sent Events.

    The connection stays open until the client disconnects. A keepalive
    comment is sent every 15 seconds to detect dead connections.

    On first connect, clients should fetch GET /{thread_id}/history for
    existing messages, then open this stream for live updates.
    """
    manager = request.app.state.thread_manager

    # Ensure thread exists (load from store if needed)
    thread = manager._threads.get(thread_id)
    if thread is None:
        # Try loading from store
        thread = await manager._load_thread(thread_id)
    if thread is None:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")

    queue = thread.subscribe()

    async def event_generator():
        try:
            while True:
                # Check if client disconnected
                if await request.is_disconnected():
                    break

                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    event_type = event.get("type", "message")
                    event_data = json.dumps(event.get("data") or {})
                    yield f"event: {event_type}\ndata: {event_data}\n\n"
                except asyncio.TimeoutError:
                    # Send keepalive comment to detect dead connections
                    yield ": keepalive\n\n"
        finally:
            thread.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # Disable nginx buffering if proxied
        },
    )
