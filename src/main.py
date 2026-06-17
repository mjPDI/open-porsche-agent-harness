"""FastAPI application entry point.

The ``lifespan`` context manager owns the full dependency graph: copilot-api
subprocess, model selection, Slack adapter, SQLite store, and ThreadManager.
Everything is started (and torn down) there.
"""

from __future__ import annotations

import asyncio
import os
import signal
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import structlog
from fastapi import FastAPI

from .communication_channels.slack_adapter import SlackAdapter
from .config import load_config
from .context_routes import context_router, thread_context_router
from .events import EventType
from .logger import setup_logging
from .mcp_registry import MCPRegistry, MCPServerConfig
from .mcp_routes import router as mcp_router
from .mcp_routes import thread_mcp_router
from .openai_compat import router as openai_router
from .routes import hooks_router, router
from .skill_routes import router as skill_router
from .skills import SkillLoader
from .sse_routes import router as sse_router
from .status_routes import router as status_router
from .store import MessageStore
from .thread import ThreadManager
from .web_routes import mount_web_ui

logger = structlog.get_logger()

COPILOT_API_DIR = Path(__file__).resolve().parent.parent / "copilot-api"


# Copilot-api model IDs in descending priority.  These are *not* litellm
# names — the ``openai/`` routing prefix is added at call time in
# agent_runloop.py.
MODEL_PREFERENCE = [
    "claude-haiku-4.5",
    "claude-sonnet-4.6",
    "claude-opus-4.6",
]

# Auto-generated at startup so developers can see which models the running
# copilot-api instance actually exposes, without hitting the API themselves.
MODELS_DOC_PATH = (
    Path(__file__).resolve().parent.parent / ".agents" / "docs" / "COPILOT_MODELS.md"
)


async def _wait_for_copilot(base_url: str, timeout: int) -> None:
    """Poll copilot-api /v1/models every 0.5 s until it returns 200.

    This is the startup gate — no other service initialisation proceeds
    until copilot-api is confirmed healthy.
    """
    async with httpx.AsyncClient() as client:
        for _ in range(timeout * 2):  # poll every 0.5s
            try:
                resp = await client.get(f"{base_url}/v1/models")
                if resp.status_code == 200:
                    logger.info("copilot_api_ready", base_url=base_url)
                    return
            except httpx.ConnectError:
                pass
            await asyncio.sleep(0.5)
    raise RuntimeError(
        f"copilot-api did not become ready at {base_url} within {timeout}s"
    )


async def _fetch_available_models(base_url: str) -> list[dict]:
    """Fetch the model list from copilot-api.

    Side-effect: writes ``MODELS_DOC_PATH`` via :func:`_save_models_doc`
    so the available-model reference doc is always up-to-date.
    """
    async with httpx.AsyncClient() as client:
        resp = await client.get(f"{base_url}/v1/models")
        resp.raise_for_status()
        data = resp.json()
    models = data.get("data", [])
    _save_models_doc(models)
    return models


def _save_models_doc(models: list[dict]) -> None:
    """Write the available models to a reference doc."""
    from datetime import datetime, timezone

    lines = [
        "# Available Copilot Proxy Models",
        "",
        f"*Auto-generated at server startup — {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S UTC}*",
        "",
        "| ID | Display Name | Owner |",
        "|---|---|---|",
    ]
    for m in models:
        lines.append(
            f"| `{m['id']}` | {m.get('display_name', '')} | {m.get('owned_by', '')} |"
        )
    lines.append("")
    MODELS_DOC_PATH.write_text("\n".join(lines))


def _select_model(models: list[dict], configured_default: str) -> str:
    """Pick the best model from the available list.

    Fallback chain:
      1. First match in ``MODEL_PREFERENCE``.
      2. ``configured_default`` if it appears in the available list.
      3. ``configured_default`` even if absent — we let the call fail at
         request time rather than refusing to start.
    """
    available_ids = {m["id"] for m in models}
    for preferred in MODEL_PREFERENCE:
        if preferred in available_ids:
            return preferred
    if configured_default in available_ids:
        return configured_default
    # Last resort: return configured default and let it fail at call time
    return configured_default


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage all service dependencies for the FastAPI app.

    Startup order:
      1. Config & logging
      2. copilot-api subprocess (node)
      3. Model selection (from copilot-api's advertised list)
      4. Slack adapter (if tokens present)
      5. SQLite message store
      6. ThreadManager

    Shutdown is the reverse.  Set ``SKIP_COPILOT_API=1`` to bypass
    steps 2-3 (used by the test suite to run against mocks).
    """
    config = load_config()
    setup_logging(config)

    app.state.config = config
    app.state.started_at = time.time()

    api_base = None
    process = None
    tasks = []

    # Start copilot-api as a background process (skip in test mode)
    if not os.environ.get("SKIP_COPILOT_API"):
        copilot_port = config.copilot.port
        api_base = f"http://localhost:{copilot_port}/v1"

        process = await asyncio.create_subprocess_exec(
            "node",
            "dist/main.js",
            "start",
            "--port",
            str(copilot_port),
            cwd=COPILOT_API_DIR,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        app.state.copilot_process = process

        # Stream copilot-api stdout/stderr into structlog so child-process
        # output appears in the harness's own log stream.
        async def pipe_output(stream, prefix: str):
            async for line in stream:
                logger.info(
                    "copilot_api", stream=prefix, message=line.decode().rstrip()
                )

        tasks = [
            asyncio.create_task(pipe_output(process.stdout, "out")),
            asyncio.create_task(pipe_output(process.stderr, "err")),
        ]

        # Wait for copilot-api to be ready before starting the thread manager
        await _wait_for_copilot(
            f"http://localhost:{copilot_port}", config.copilot.startup_timeout
        )

        # Use openai/ prefix so litellm routes through the proxy
        # regardless of the underlying model name
        api_base = f"http://localhost:{copilot_port}/v1"

        # Fetch available models, save reference doc, and pick the best one
        models = await _fetch_available_models(f"http://localhost:{copilot_port}")
        model = _select_model(models, config.model.default)
        logger.info(
            "model_selected",
            model=model,
            configured=config.model.default,
            available=[m["id"] for m in models],
        )
    else:
        model = config.model.default

    # Set up Slack adapter if enabled in config and tokens are present
    adapter = None
    slack_bot_token = os.environ.get("SLACK_BOT_TOKEN")
    slack_app_token = os.environ.get("SLACK_APP_TOKEN")
    if config.channel.enabled and slack_bot_token and slack_app_token:
        respond_to = {EventType(e) for e in config.channel.respond_to}
        adapter = SlackAdapter(
            bot_token=slack_bot_token,
            app_token=slack_app_token,
            respond_to=respond_to,
        )

    # Initialize message store
    store = MessageStore(config.storage.db_path)
    await store.init()
    app.state.store = store

    # Start FTS5 background rebuild daemon — safety net that catches any
    # FTS index drift (e.g. from manual DB edits or crash mid-write).
    # Inline sync on create/update/delete handles the normal case.
    fts_interval = config.storage.fts_rebuild_interval
    fts_task: asyncio.Task | None = None

    async def _fts_sync_loop(interval: int) -> None:
        """Periodically rebuild the FTS5 index from the content table."""
        while True:
            await asyncio.sleep(interval)
            try:
                await store.rebuild_fts_index()
                logger.debug("fts_rebuild_complete")
            except Exception:
                logger.warning("fts_rebuild_failed", exc_info=True)

    if fts_interval > 0:
        fts_task = asyncio.create_task(_fts_sync_loop(fts_interval))
        logger.info("fts_sync_started", interval_seconds=fts_interval)

    # Initialize skill loader
    skill_loader = SkillLoader()
    app.state.skill_loader = skill_loader

    # Initialize thread manager with the proxy URL
    app.state.thread_manager = ThreadManager(
        model=model,
        api_base=api_base,
        adapter=adapter,
        store=store,
        skill_loader=skill_loader,
    )

    # Start MCP registry
    mcp_configs = [
        MCPServerConfig(
            name=entry.name,
            transport=entry.transport,
            command=entry.command,
            args=entry.args,
            env=entry.env,
            url=entry.url,
            headers=entry.headers,
            description=entry.description,
        )
        for entry in config.mcp.servers
    ]
    registry = MCPRegistry(mcp_configs) if mcp_configs else None
    app.state.mcp_registry = registry
    if registry:
        await registry.start()
        logger.info("mcp_registry_started", server_count=len(mcp_configs))
    else:
        app.state.mcp_registry = None

    app.state.thread_manager.mcp_registry = registry

    # Start adapter after ThreadManager so it can push events
    if adapter:
        await adapter.start(app.state.thread_manager)
        logger.info("slack_adapter_started")

    logger.info(
        "server_started",
        model=model,
        api_base=api_base or "direct",
        slack=adapter is not None,
        db=config.storage.db_path,
    )

    yield

    # Shutdown
    if fts_task is not None:
        fts_task.cancel()
    if adapter:
        await adapter.stop()
    await app.state.thread_manager.shutdown()
    if app.state.mcp_registry:
        await app.state.mcp_registry.shutdown()
    await store.close()

    if process is not None:
        process.send_signal(signal.SIGTERM)
        try:
            await asyncio.wait_for(process.wait(), timeout=5)
        except TimeoutError:
            process.kill()

    for task in tasks:
        task.cancel()


app = FastAPI(
    title="Agentic Workflows Harness",
    version="0.2.0",
    description=(
        "Agent harness for agentic workflows. Manages conversation threads, "
        "routes events through an LLM invocation loop, and bridges to "
        "communication channels (Slack, HTTP, OpenAI-compatible UIs)."
    ),
    lifespan=lifespan,
)
API_PREFIX = "/harness-api-v1"
app.include_router(router, prefix=API_PREFIX)
app.include_router(hooks_router, prefix=API_PREFIX)
app.include_router(openai_router)
app.include_router(mcp_router, prefix=API_PREFIX)
app.include_router(thread_mcp_router, prefix=f"{API_PREFIX}/threads")
app.include_router(skill_router, prefix=API_PREFIX)
app.include_router(context_router, prefix=API_PREFIX)
app.include_router(thread_context_router, prefix=API_PREFIX)
app.include_router(status_router, prefix=API_PREFIX)
app.include_router(sse_router, prefix=f"{API_PREFIX}/threads")


# Mount web UI last — the catch-all must not shadow API routes
mount_web_ui(app)
