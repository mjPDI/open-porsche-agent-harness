"""Integration tests for MCP server management and tool routing."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

from .conftest import (
    FakeFunction,
    FakeToolCall,
    make_text_response,
    make_tool_response,
)


class TestMCPServerEndpoints:
    async def test_list_servers_empty_by_default(self, client):
        """GET /mcp/servers returns empty list when no MCP servers are configured."""
        resp = await client.get("/mcp/servers")
        assert resp.status_code == 200
        data = resp.json()
        assert data["servers"] == []

    async def test_get_thread_servers_default_empty(self, client, mock_llm):
        """A newly created thread has no MCP servers attached."""
        resp = await client.post("/threads", json={"content": "Hello"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        resp = await client.get(f"/threads/{thread_id}/servers")
        assert resp.status_code == 200
        data = resp.json()
        assert data["thread_id"] == thread_id
        assert data["servers"] == []

    async def test_set_thread_servers_unknown_server(self, client, mock_llm):
        """PUT /threads/{id}/servers with unknown server names returns 400."""
        resp = await client.post("/threads", json={"content": "Setup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        resp = await client.put(
            f"/threads/{thread_id}/servers",
            json={"servers": ["nonexistent"]},
        )
        # With no registry configured, the validation is skipped (registry is None),
        # so it should succeed. With a registry it would be 400.
        # In test env, mcp_registry is None so unknown servers pass validation.
        # Let's test with a mock registry to get the 400.
        manager = client._transport.app.state.thread_manager
        mock_registry = MagicMock()
        mock_registry.get_available_servers.return_value = [
            {"name": "jira", "description": "", "tools": [], "connected": False}
        ]
        client._transport.app.state.mcp_registry = mock_registry

        resp = await client.put(
            f"/threads/{thread_id}/servers",
            json={"servers": ["nonexistent"]},
        )
        assert resp.status_code == 400
        assert "nonexistent" in resp.json()["detail"]

        # Clean up
        client._transport.app.state.mcp_registry = None

    async def test_put_servers_happy_path(self, client, mock_llm):
        """PUT /threads/{id}/servers sets servers and GET confirms them."""
        # Create thread
        resp = await client.post("/threads", json={"content": "Setup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        # Set up a mock registry with known servers
        mock_registry = MagicMock()
        mock_registry.get_available_servers.return_value = [
            {"name": "jira", "description": "Jira", "tools": [], "connected": True},
            {
                "name": "confluence",
                "description": "Confluence",
                "tools": [],
                "connected": True,
            },
        ]
        client._transport.app.state.mcp_registry = mock_registry

        # PUT servers
        resp = await client.put(
            f"/threads/{thread_id}/servers",
            json={"servers": ["jira", "confluence"]},
        )
        assert resp.status_code == 200
        assert resp.json()["servers"] == ["jira", "confluence"]

        # GET confirms
        resp = await client.get(f"/threads/{thread_id}/servers")
        assert resp.status_code == 200
        assert resp.json()["servers"] == ["jira", "confluence"]

        # Clean up
        client._transport.app.state.mcp_registry = None

    async def test_get_thread_servers_not_found(self, client):
        """GET /threads/{fake-id}/servers returns 404 for unknown thread."""
        resp = await client.get("/threads/fake-id/servers")
        assert resp.status_code == 404


class TestMCPToolRouting:
    async def test_static_tool_still_works(self, client, mock_llm, register_tool):
        """Existing static tools continue to work with MCP support present."""
        register_tool("echo", lambda msg: msg, description="echo", parameters={})

        tc = FakeToolCall(
            id="tc-1",
            function=FakeFunction(name="echo", arguments='{"msg": "hi"}'),
        )
        mock_llm.side_effect = [
            make_tool_response([tc]),
            make_text_response("Echo result: hi"),
        ]

        resp = await client.post("/threads", json={"content": "Say hi"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.2)

        resp = await client.get(f"/threads/{thread_id}/history")
        history = resp.json()
        tool_msgs = [m for m in history if m.get("role") == "tool"]
        assert len(tool_msgs) >= 1
        assistant_msgs = [m for m in history if m.get("role") == "assistant"]
        assert any("Echo result" in m["content"] for m in assistant_msgs)

    async def test_mcp_tool_routes_to_registry(self, client, mock_llm):
        """MCP-namespaced tool calls route through the MCP registry."""
        # Set up mock registry
        mock_registry = MagicMock()
        mock_registry.get_tools_for_thread.return_value = [
            {
                "type": "function",
                "function": {
                    "name": "jira__search_issues",
                    "description": "Search issues",
                    "parameters": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                    },
                },
            }
        ]
        mock_registry.call_tool = AsyncMock(return_value="Found 3 issues")

        manager = client._transport.app.state.thread_manager
        manager.mcp_registry = mock_registry

        # Create thread and wait for initial processing
        resp = await client.post("/threads", json={"content": "setup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        # Attach MCP server to thread
        thread = manager._threads[thread_id]
        thread.mcp_servers = ["jira"]

        # Mock LLM: first call returns MCP tool call, second returns text
        mock_llm.side_effect = [
            make_tool_response(
                [
                    FakeToolCall(
                        id="tc1",
                        function=FakeFunction(
                            name="jira__search_issues",
                            arguments='{"query": "bug"}',
                        ),
                    )
                ],
                content="Let me search for that",
            ),
            make_text_response("I found 3 issues matching your query."),
        ]

        await client.post(
            f"/threads/{thread_id}/message", json={"content": "find bugs"}
        )
        await asyncio.sleep(0.2)

        # Verify the MCP tool was called with correct arguments
        mock_registry.call_tool.assert_called_once_with(
            "jira__search_issues", {"query": "bug"}
        )

        # Verify the tool result made it into history
        resp = await client.get(f"/threads/{thread_id}/history")
        history = resp.json()
        tool_msgs = [m for m in history if m.get("role") == "tool"]
        assert any("Found 3 issues" in m["content"] for m in tool_msgs)

        # Clean up
        manager.mcp_registry = None

    async def test_mcp_tool_call_error_appears_in_history(self, client, mock_llm):
        """When an MCP tool call fails, the error message appears in history."""
        mock_registry = MagicMock()
        mock_registry.get_tools_for_thread.return_value = [
            {
                "type": "function",
                "function": {
                    "name": "jira__create_issue",
                    "description": "Create a Jira issue",
                    "parameters": {
                        "type": "object",
                        "properties": {"title": {"type": "string"}},
                    },
                },
            }
        ]
        mock_registry.call_tool = AsyncMock(side_effect=Exception("Connection refused"))

        manager = client._transport.app.state.thread_manager
        manager.mcp_registry = mock_registry

        resp = await client.post("/threads", json={"content": "setup"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        thread = manager._threads[thread_id]
        thread.mcp_servers = ["jira"]

        mock_llm.side_effect = [
            make_tool_response(
                [
                    FakeToolCall(
                        id="tc1",
                        function=FakeFunction(
                            name="jira__create_issue",
                            arguments='{"title": "Bug report"}',
                        ),
                    )
                ],
                content="Creating issue",
            ),
            make_text_response("I encountered an error creating the issue."),
        ]

        await client.post(
            f"/threads/{thread_id}/message", json={"content": "create a bug"}
        )
        await asyncio.sleep(0.2)

        resp = await client.get(f"/threads/{thread_id}/history")
        history = resp.json()
        tool_msgs = [m for m in history if m.get("role") == "tool"]
        assert any("Connection refused" in m["content"] for m in tool_msgs)

        manager.mcp_registry = None

    async def test_put_servers_then_mcp_tools_available(self, client, mock_llm):
        """Setting servers via API makes MCP tools available for the next message."""
        mock_registry = MagicMock()
        mock_registry.get_available_servers.return_value = [
            {
                "name": "jira",
                "description": "Jira",
                "tools": ["search_issues"],
                "connected": True,
            },
        ]
        mock_registry.get_tools_for_thread.return_value = [
            {
                "type": "function",
                "function": {
                    "name": "jira__search_issues",
                    "description": "Search",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ]
        mock_registry.call_tool = AsyncMock(return_value="Issue-123: Fix login")

        manager = client._transport.app.state.thread_manager
        manager.mcp_registry = mock_registry
        client._transport.app.state.mcp_registry = mock_registry

        # Create thread
        resp = await client.post("/threads", json={"content": "init"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        # Attach servers via API
        resp = await client.put(
            f"/threads/{thread_id}/servers",
            json={"servers": ["jira"]},
        )
        assert resp.status_code == 200

        # LLM calls the MCP tool
        mock_llm.side_effect = [
            make_tool_response(
                [
                    FakeToolCall(
                        id="tc1",
                        function=FakeFunction(
                            name="jira__search_issues", arguments="{}"
                        ),
                    )
                ],
            ),
            make_text_response("Found Issue-123"),
        ]

        await client.post(
            f"/threads/{thread_id}/message", json={"content": "search issues"}
        )
        await asyncio.sleep(0.2)

        mock_registry.call_tool.assert_called_once()

        resp = await client.get(f"/threads/{thread_id}/history")
        history = resp.json()
        tool_msgs = [m for m in history if m.get("role") == "tool"]
        assert any("Issue-123" in m["content"] for m in tool_msgs)

        manager.mcp_registry = None
        client._transport.app.state.mcp_registry = None


class TestThreadServerPersistence:
    async def test_servers_persist_after_eviction(self, client, mock_llm):
        """MCP server assignments survive thread eviction and reload."""
        resp = await client.post("/threads", json={"content": "test"})
        thread_id = resp.json()["thread_id"]
        await asyncio.sleep(0.1)

        manager = client._transport.app.state.thread_manager
        thread = manager._threads[thread_id]
        thread.mcp_servers = ["jira", "confluence"]

        # Persist to store
        if manager.store:
            await manager.store.update_thread_servers(thread_id, ["jira", "confluence"])

        # Evict from memory
        if thread._task:
            thread._task.cancel()
            try:
                await thread._task
            except asyncio.CancelledError:
                pass
        del manager._threads[thread_id]

        # Access via API triggers lazy load
        resp = await client.post(
            f"/threads/{thread_id}/message", json={"content": "hello again"}
        )
        assert resp.status_code == 200
        await asyncio.sleep(0.1)

        # Verify servers were restored
        reloaded = manager._threads[thread_id]
        assert reloaded.mcp_servers == ["jira", "confluence"]
