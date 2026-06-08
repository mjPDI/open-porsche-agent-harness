"""
MCP Registry — manages connections to external MCP (Model Context Protocol) servers.

MCP servers are configured globally in config.yml and managed by an MCPRegistry.
Individual threads select which servers they want from the pool. Each server
connection is wrapped in an MCPConnection that handles lifecycle, tool discovery,
and tool invocation.

See: https://modelcontextprotocol.io
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from dataclasses import dataclass, field

import structlog
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamablehttp_client
from mcp.types import Tool

log = structlog.get_logger()


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@dataclass
class MCPServerConfig:
    """Parsed MCP server configuration from config.yml."""

    name: str
    transport: str  # "stdio" or "http"
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    description: str = ""


# ---------------------------------------------------------------------------
# Single connection
# ---------------------------------------------------------------------------


class MCPConnection:
    """Wraps a single MCP client session with lifecycle management."""

    def __init__(self, config: MCPServerConfig) -> None:
        self.config = config
        self.name = config.name
        self._session: ClientSession | None = None
        self._tools: list[Tool] = []
        self._connected = False
        self._exit_stack: AsyncExitStack | None = None

    # -- lifecycle -----------------------------------------------------------

    async def connect(self) -> None:
        """Open the transport and initialise the MCP session."""
        stack = AsyncExitStack()
        self._exit_stack = stack

        if self.config.transport == "stdio":
            if not self.config.command:
                raise ValueError(
                    f"MCP server '{self.name}': stdio transport requires a command"
                )
            params = StdioServerParameters(
                command=self.config.command,
                args=self.config.args,
                env=self.config.env or None,
            )
            read, write = await stack.enter_async_context(stdio_client(params))
        elif self.config.transport == "http":
            if not self.config.url:
                raise ValueError(
                    f"MCP server '{self.name}': http transport requires a url"
                )
            read, write, _ = await stack.enter_async_context(
                streamablehttp_client(url=self.config.url, headers=self.config.headers)
            )
        else:
            raise ValueError(
                f"MCP server '{self.name}': unsupported transport '{self.config.transport}'"
            )

        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        self._session = session
        self._connected = True

        await self._refresh_tools()
        log.info(
            "mcp_server_connected",
            server=self.name,
            transport=self.config.transport,
            tool_count=len(self._tools),
        )

    async def disconnect(self) -> None:
        """Close the transport and session."""
        if self._exit_stack is not None:
            await self._exit_stack.aclose()
            self._exit_stack = None
        self._session = None
        self._connected = False
        self._tools = []
        log.info("mcp_server_disconnected", server=self.name)

    # -- tool discovery ------------------------------------------------------

    async def _refresh_tools(self) -> None:
        """Fetch the tool list from the server and cache it."""
        if self._session is None:
            return
        result = await self._session.list_tools()
        self._tools = list(result.tools)

    def get_tools_litellm(self) -> list[dict]:
        """Return cached tools in litellm/OpenAI function-calling format.

        Tool names are namespaced as ``{server_name}__{tool_name}`` to avoid
        collisions across servers.
        """
        tools: list[dict] = []
        for tool in self._tools:
            tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": f"{self.name}__{tool.name}",
                        "description": tool.description or "",
                        "parameters": (
                            tool.inputSchema
                            if tool.inputSchema
                            else {"type": "object", "properties": {}}
                        ),
                    },
                }
            )
        return tools

    # -- tool invocation -----------------------------------------------------

    async def call_tool(self, tool_name: str, arguments: dict) -> str:
        """Invoke a tool on the MCP server and return the text result.

        ``tool_name`` is the *raw* server-side name (without the server prefix).
        """
        if self._session is None:
            raise RuntimeError(f"MCP server '{self.name}' is not connected")

        result = await self._session.call_tool(tool_name, arguments)

        text_parts: list[str] = []
        for item in result.content:
            if item.type == "text":
                text_parts.append(item.text)

        output = "\n".join(text_parts)
        if result.isError:
            output = f"Error: {output}"
        return output

    # -- properties ----------------------------------------------------------

    @property
    def is_connected(self) -> bool:
        """Whether this connection is active."""
        return self._connected


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


class MCPRegistry:
    """Manages the pool of MCP server connections."""

    def __init__(self, configs: list[MCPServerConfig]) -> None:
        self._configs: dict[str, MCPServerConfig] = {c.name: c for c in configs}
        self._connections: dict[str, MCPConnection] = {}

    # -- lifecycle -----------------------------------------------------------

    async def start(self) -> None:
        """Connect to all configured MCP servers.

        Failures are logged and skipped — one broken server does not prevent
        the rest from connecting.
        """
        for name, config in self._configs.items():
            conn = MCPConnection(config)
            try:
                await conn.connect()
                self._connections[name] = conn
            except Exception:
                log.warning(
                    "mcp_server_connect_failed",
                    server=name,
                    exc_info=True,
                )

    async def shutdown(self) -> None:
        """Disconnect all MCP servers."""
        for name, conn in list(self._connections.items()):
            try:
                await conn.disconnect()
            except Exception:
                log.warning(
                    "mcp_server_disconnect_failed",
                    server=name,
                    exc_info=True,
                )
        self._connections.clear()

    # -- discovery -----------------------------------------------------------

    def get_available_servers(self) -> list[dict]:
        """Return metadata for every configured server.

        Each entry contains the server name, description, tool names, and
        connection status.
        """
        servers: list[dict] = []
        for name, config in self._configs.items():
            conn = self._connections.get(name)
            connected = conn.is_connected if conn else False
            tool_names = (
                [tool.name for tool in conn._tools] if conn and connected else []
            )
            servers.append(
                {
                    "name": name,
                    "description": config.description,
                    "tools": tool_names,
                    "connected": connected,
                }
            )
        return servers

    def get_tools_for_thread(self, server_names: list[str]) -> list[dict]:
        """Return merged litellm-format tools for the requested servers.

        Servers that are not connected are silently skipped.
        """
        tools: list[dict] = []
        for name in server_names:
            conn = self._connections.get(name)
            if conn and conn.is_connected:
                tools.extend(conn.get_tools_litellm())
        return tools

    # -- invocation ----------------------------------------------------------

    @staticmethod
    def parse_tool_name(namespaced_name: str) -> tuple[str, str]:
        """Split ``server__tool`` into ``(server_name, tool_name)``.

        Raises ``ValueError`` if the name does not contain the ``__`` separator.
        """
        if "__" not in namespaced_name:
            raise ValueError(
                f"Invalid namespaced tool name '{namespaced_name}': "
                "expected format 'server__tool'"
            )
        server_name, tool_name = namespaced_name.split("__", 1)
        return server_name, tool_name

    async def call_tool(self, namespaced_name: str, arguments: dict) -> str:
        """Route a namespaced tool call to the correct MCP server.

        Raises ``KeyError`` if the server is not found or not connected.
        """
        server_name, tool_name = self.parse_tool_name(namespaced_name)

        conn = self._connections.get(server_name)
        if conn is None or not conn.is_connected:
            raise KeyError(
                f"MCP server '{server_name}' is not connected or does not exist"
            )

        return await conn.call_tool(tool_name, arguments)
