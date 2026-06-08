"""Unit tests for MCPRegistry, MCPConnection, and MCPServerConfig."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from src.mcp_registry import MCPConnection, MCPRegistry, MCPServerConfig


class TestMCPConnection:
    def test_not_connected_initially(self):
        conn = MCPConnection(
            MCPServerConfig(name="test", transport="stdio", command="echo")
        )
        assert conn.is_connected is False
        assert conn.name == "test"

    def test_get_tools_litellm_empty_when_disconnected(self):
        conn = MCPConnection(
            MCPServerConfig(name="test", transport="stdio", command="echo")
        )
        assert conn.get_tools_litellm() == []

    def test_get_tools_litellm_namespaces_tools(self):
        conn = MCPConnection(
            MCPServerConfig(name="jira", transport="stdio", command="echo")
        )

        fake_tool = MagicMock()
        fake_tool.name = "search_issues"
        fake_tool.description = "Search Jira issues"
        fake_tool.inputSchema = {
            "type": "object",
            "properties": {"query": {"type": "string"}},
        }
        conn._tools = [fake_tool]

        tools = conn.get_tools_litellm()
        assert len(tools) == 1
        assert tools[0]["type"] == "function"
        assert tools[0]["function"]["name"] == "jira__search_issues"
        assert tools[0]["function"]["description"] == "Search Jira issues"
        assert (
            tools[0]["function"]["parameters"]["properties"]["query"]["type"]
            == "string"
        )

    def test_get_tools_litellm_default_schema(self):
        """When inputSchema is None, should use a default empty-object schema."""
        conn = MCPConnection(
            MCPServerConfig(name="srv", transport="stdio", command="echo")
        )

        fake_tool = MagicMock()
        fake_tool.name = "ping"
        fake_tool.description = "Ping the server"
        fake_tool.inputSchema = None
        conn._tools = [fake_tool]

        tools = conn.get_tools_litellm()
        assert len(tools) == 1
        assert tools[0]["function"]["parameters"] == {
            "type": "object",
            "properties": {},
        }

    def test_get_tools_litellm_multiple_tools(self):
        """Multiple tools should all be namespaced and returned."""
        conn = MCPConnection(
            MCPServerConfig(name="gh", transport="stdio", command="echo")
        )

        tool_a = MagicMock()
        tool_a.name = "list_prs"
        tool_a.description = "List PRs"
        tool_a.inputSchema = {"type": "object", "properties": {}}

        tool_b = MagicMock()
        tool_b.name = "create_issue"
        tool_b.description = "Create issue"
        tool_b.inputSchema = {
            "type": "object",
            "properties": {"title": {"type": "string"}},
        }

        conn._tools = [tool_a, tool_b]

        tools = conn.get_tools_litellm()
        assert len(tools) == 2
        names = [t["function"]["name"] for t in tools]
        assert names == ["gh__list_prs", "gh__create_issue"]

    async def test_call_tool_with_mocked_session(self):
        """call_tool delegates to the session and extracts text content."""
        from unittest.mock import AsyncMock, MagicMock

        conn = MCPConnection(
            MCPServerConfig(name="jira", transport="stdio", command="echo")
        )

        # Mock a connected session
        mock_session = AsyncMock()
        mock_result = MagicMock()
        text_item = MagicMock()
        text_item.type = "text"
        text_item.text = "Found 5 issues"
        mock_result.content = [text_item]
        mock_result.isError = False
        mock_session.call_tool.return_value = mock_result

        conn._session = mock_session
        conn._connected = True

        result = await conn.call_tool("search_issues", {"query": "bug"})

        assert result == "Found 5 issues"
        mock_session.call_tool.assert_called_once_with(
            "search_issues", {"query": "bug"}
        )

    async def test_call_tool_error_result(self):
        """call_tool prefixes 'Error: ' when isError is True."""
        from unittest.mock import AsyncMock, MagicMock

        conn = MCPConnection(
            MCPServerConfig(name="jira", transport="stdio", command="echo")
        )

        mock_session = AsyncMock()
        mock_result = MagicMock()
        text_item = MagicMock()
        text_item.type = "text"
        text_item.text = "Permission denied"
        mock_result.content = [text_item]
        mock_result.isError = True
        mock_session.call_tool.return_value = mock_result

        conn._session = mock_session
        conn._connected = True

        result = await conn.call_tool("create_issue", {"title": "test"})
        assert result == "Error: Permission denied"

    async def test_call_tool_raises_when_disconnected(self):
        """call_tool raises RuntimeError when not connected."""
        conn = MCPConnection(
            MCPServerConfig(name="jira", transport="stdio", command="echo")
        )

        with pytest.raises(RuntimeError, match="not connected"):
            await conn.call_tool("search", {})

    async def test_disconnect_clears_state(self):
        """disconnect resets connection state."""
        from contextlib import AsyncExitStack
        from unittest.mock import AsyncMock

        conn = MCPConnection(
            MCPServerConfig(name="test", transport="stdio", command="echo")
        )
        conn._connected = True
        conn._session = AsyncMock()
        conn._exit_stack = AsyncExitStack()

        fake_tool = MagicMock()
        fake_tool.name = "tool1"
        fake_tool.description = "desc"
        fake_tool.inputSchema = None
        conn._tools = [fake_tool]

        await conn.disconnect()

        assert conn.is_connected is False
        assert conn._session is None
        assert conn._tools == []
        assert conn._exit_stack is None

    async def test_call_tool_ignores_non_text_content(self):
        """call_tool only extracts text-type content items."""
        from unittest.mock import AsyncMock, MagicMock

        conn = MCPConnection(
            MCPServerConfig(name="fs", transport="stdio", command="echo")
        )

        mock_session = AsyncMock()
        mock_result = MagicMock()

        text_item = MagicMock()
        text_item.type = "text"
        text_item.text = "file contents here"

        image_item = MagicMock()
        image_item.type = "image"

        mock_result.content = [image_item, text_item]
        mock_result.isError = False
        mock_session.call_tool.return_value = mock_result

        conn._session = mock_session
        conn._connected = True

        result = await conn.call_tool("read_file", {"path": "/tmp/test"})
        assert result == "file contents here"


class TestMCPRegistry:
    def test_empty_registry(self):
        registry = MCPRegistry([])
        assert registry.get_available_servers() == []

    def test_get_available_servers_shows_unconnected(self):
        configs = [
            MCPServerConfig(
                name="jira", transport="stdio", command="echo", description="Jira"
            ),
            MCPServerConfig(
                name="confluence", transport="http", url="http://example.com"
            ),
        ]
        registry = MCPRegistry(configs)

        servers = registry.get_available_servers()
        assert len(servers) == 2

        jira = next(s for s in servers if s["name"] == "jira")
        assert jira["connected"] is False
        assert jira["tools"] == []
        assert jira["description"] == "Jira"

        confluence = next(s for s in servers if s["name"] == "confluence")
        assert confluence["connected"] is False

    def test_parse_tool_name_valid(self):
        server, tool = MCPRegistry.parse_tool_name("jira__search")
        assert server == "jira"
        assert tool == "search"

    def test_parse_tool_name_multiple_separators(self):
        server, tool = MCPRegistry.parse_tool_name("server__tool__sub")
        assert server == "server"
        assert tool == "tool__sub"

    def test_parse_tool_name_invalid(self):
        with pytest.raises(ValueError, match="expected format"):
            MCPRegistry.parse_tool_name("no_separator")

    def test_parse_tool_name_invalid_no_double_underscore(self):
        with pytest.raises(ValueError, match="expected format"):
            MCPRegistry.parse_tool_name("simpletool")

    def test_get_tools_for_thread_skips_disconnected(self):
        configs = [
            MCPServerConfig(name="jira", transport="stdio", command="echo"),
        ]
        registry = MCPRegistry(configs)
        # Don't call start() — server is not connected
        tools = registry.get_tools_for_thread(["jira"])
        assert tools == []

    def test_get_tools_for_thread_unknown_server_returns_empty(self):
        registry = MCPRegistry([])
        tools = registry.get_tools_for_thread(["nonexistent"])
        assert tools == []

    async def test_call_tool_unknown_server(self):
        registry = MCPRegistry([])
        with pytest.raises(KeyError, match="not connected or does not exist"):
            await registry.call_tool("nonexistent__tool", {})

    async def test_call_tool_disconnected_server(self):
        configs = [
            MCPServerConfig(name="jira", transport="stdio", command="echo"),
        ]
        registry = MCPRegistry(configs)
        # Not started — no connections exist
        with pytest.raises(KeyError, match="not connected or does not exist"):
            await registry.call_tool("jira__search", {"query": "test"})
