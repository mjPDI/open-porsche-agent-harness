"""MCP server management API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

router = APIRouter(prefix="/mcp", tags=["mcp"])


class ServerListResponse(BaseModel):
    """Response for GET /mcp/servers."""

    servers: list[dict]


class ServerToolItem(BaseModel):
    """A single tool exposed by an MCP server."""

    name: str
    description: str
    parameters: dict


class ServerToolsResponse(BaseModel):
    """Response for GET /mcp/servers/{name}/tools."""

    server: str
    connected: bool
    tools: list[ServerToolItem]


class ThreadServersRequest(BaseModel):
    """Request body for PUT /threads/{id}/servers."""

    servers: list[str]


class ThreadServersResponse(BaseModel):
    """Response for GET/PUT /threads/{id}/servers."""

    thread_id: str
    servers: list[str]


@router.get("/servers", response_model=ServerListResponse)
async def list_available_servers(request: Request):
    """List all configured MCP servers and their connection status."""
    registry = request.app.state.mcp_registry
    if registry is None:
        return ServerListResponse(servers=[])
    return ServerListResponse(servers=registry.get_available_servers())


@router.get("/servers/{name}/tools", response_model=ServerToolsResponse)
async def get_server_tools(name: str, request: Request):
    """List tools for a specific MCP server.

    Returns the raw (non-namespaced) tool info for the given server.
    """
    registry = request.app.state.mcp_registry
    if registry is None:
        raise HTTPException(status_code=404, detail=f"MCP server '{name}' not found")

    # Check if server is configured at all
    if name not in registry._configs:
        raise HTTPException(status_code=404, detail=f"MCP server '{name}' not found")

    conn = registry._connections.get(name)
    if conn is None or not conn.is_connected:
        return ServerToolsResponse(server=name, connected=False, tools=[])

    tools = [
        ServerToolItem(
            name=tool.name,
            description=tool.description or "",
            parameters=(
                tool.inputSchema
                if tool.inputSchema
                else {"type": "object", "properties": {}}
            ),
        )
        for tool in conn._tools
    ]
    return ServerToolsResponse(server=name, connected=True, tools=tools)


thread_mcp_router = APIRouter(tags=["threads"])


@thread_mcp_router.get("/{thread_id}/servers", response_model=ThreadServersResponse)
async def get_thread_servers(thread_id: str, request: Request):
    """Get the MCP servers attached to a thread."""
    manager = request.app.state.thread_manager
    # Check in-memory first, then try store
    thread = manager._threads.get(thread_id)
    if thread:
        return ThreadServersResponse(thread_id=thread_id, servers=thread.mcp_servers)
    # Not in memory — check store
    if manager.store:
        row = await manager.store.get_thread(thread_id)
        if row:
            metadata = row.get("metadata") or {}
            servers = (
                metadata.get("mcp_servers", []) if isinstance(metadata, dict) else []
            )
            return ThreadServersResponse(thread_id=thread_id, servers=servers)
    raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")


@thread_mcp_router.put("/{thread_id}/servers", response_model=ThreadServersResponse)
async def set_thread_servers(
    thread_id: str, body: ThreadServersRequest, request: Request
):
    """Set the MCP servers for a thread.

    Validates that all requested servers exist in the registry.
    """
    manager = request.app.state.thread_manager
    registry = request.app.state.mcp_registry

    # Validate server names against the registry
    if registry:
        available = {s["name"] for s in registry.get_available_servers()}
        unknown = set(body.servers) - available
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown MCP servers: {', '.join(sorted(unknown))}",
            )

    # Update in-memory thread if loaded
    thread = manager._threads.get(thread_id)
    if thread:
        thread.mcp_servers = body.servers

    # Persist to store
    if manager.store:
        row = await manager.store.get_thread(thread_id)
        if row is None:
            if thread is None:
                raise HTTPException(
                    status_code=404, detail=f"Thread '{thread_id}' not found"
                )
        await manager.store.update_thread_servers(thread_id, body.servers)
    elif thread is None:
        raise HTTPException(status_code=404, detail=f"Thread '{thread_id}' not found")

    return ThreadServersResponse(thread_id=thread_id, servers=body.servers)
