"""System status API endpoint."""

from __future__ import annotations

import time

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter(tags=["status"])


# --- Response models ---


class MCPServerStatus(BaseModel):
    """Connection status for a single MCP server."""

    name: str
    connected: bool
    tool_count: int


class StatusResponse(BaseModel):
    """Response for GET /status."""

    status: str
    uptime_seconds: float
    model: str
    thread_count: int
    mcp_servers: list[MCPServerStatus]
    slack_connected: bool
    channel_enabled: bool


# --- Route ---


@router.get("/status", response_model=StatusResponse)
async def get_status(request: Request):
    """Return system status information.

    Includes uptime, model, thread count, MCP server health, and
    channel connectivity.
    """
    started_at: float = getattr(request.app.state, "started_at", time.time())
    config = getattr(request.app.state, "config", None)
    manager = request.app.state.thread_manager
    registry = request.app.state.mcp_registry

    # MCP servers
    mcp_servers: list[MCPServerStatus] = []
    if registry:
        for server in registry.get_available_servers():
            mcp_servers.append(
                MCPServerStatus(
                    name=server["name"],
                    connected=server["connected"],
                    tool_count=len(server.get("tools", [])),
                )
            )

    # Slack / channel
    slack_connected = manager.adapter is not None
    channel_enabled = config.channel.enabled if config else False

    return StatusResponse(
        status="running",
        uptime_seconds=round(time.time() - started_at, 2),
        model=manager.model,
        thread_count=len(manager._threads),
        mcp_servers=mcp_servers,
        slack_connected=slack_connected,
        channel_enabled=channel_enabled,
    )
