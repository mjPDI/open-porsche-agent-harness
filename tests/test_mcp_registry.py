"""Unit tests for MCPRegistry, MCPConnection, and MCPServerConfig."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from src.mcp_registry import MCPConnection, MCPRegistry, MCPServerConfig


class TestMCPServerConfig:
    def test_stdio_config(self):
        cfg = MCPServerConfig(
            name="jira",
            transport="stdio",
            command="npx",
            args=["-y", "@jira/mcp-server"],
            env={"JIRA_TOKEN": "abc"},
            description="Jira MCP server",
        )
        assert cfg.name == "jira"
        assert cfg.transport == "stdio"
        assert cfg.command == "npx"
        assert cfg.args == ["-y", "@jira/mcp-server"]
        assert cfg.env == {"JIRA_TOKEN": "abc"}
        assert cfg.description == "Jira MCP server"

    def test_http_config(self):
        cfg = MCPServerConfig(
            name="confluence",
            transport="http",
            url="https://confluence.example.com/mcp",
            headers={"Authorization": "Bearer xyz"},
            description="Confluence server",
        )
        assert cfg.name == "confluence"
        assert cfg.transport == "http"
        assert cfg.url == "https://confluence.example.com/mcp"
        assert cfg.headers == {"Authorization": "Bearer xyz"}
        assert cfg.command is None

    def test_default_fields(self):
        cfg = MCPServerConfig(name="minimal", transport="stdio")
        assert cfg.args == []
        assert cfg.env == {}
        assert cfg.headers == {}
        assert cfg.description == ""
        assert cfg.command is None
        assert cfg.url is None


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
