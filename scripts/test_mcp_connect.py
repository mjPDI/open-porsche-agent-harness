"""Quick smoke test for MCP Atlassian connection."""

import asyncio

from src.config import load_config
from src.mcp_registry import MCPRegistry, MCPServerConfig


async def main():
    config = load_config()
    configs = [
        MCPServerConfig(
            name=e.name,
            transport=e.transport,
            command=e.command,
            args=e.args,
            env=e.env,
            url=e.url,
            headers=e.headers,
            description=e.description,
        )
        for e in config.mcp.servers
    ]
    print(f"Configured servers: {[c.name for c in configs]}")

    registry = MCPRegistry(configs)
    await registry.start()

    servers = registry.get_available_servers()
    for s in servers:
        print(f"  {s['name']}: connected={s['connected']}, tools={len(s['tools'])}")
        if s["tools"]:
            for t in s["tools"][:10]:
                print(f"    - {t}")
            if len(s["tools"]) > 10:
                print(f"    ... and {len(s['tools']) - 10} more")

    await registry.shutdown()


asyncio.run(main())
