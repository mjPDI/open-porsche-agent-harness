import asyncio
import os
import signal
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import structlog
from fastapi import FastAPI

from .communication_channels.slack_adapter import SlackAdapter
from .config import load_config
from .events import EventType
from .logger import setup_logging
from .openai_compat import router as openai_router
from .routes import hooks_router, router
from .thread import ThreadManager

logger = structlog.get_logger()

COPILOT_API_DIR = Path(__file__).resolve().parent.parent / "copilot-api"


# Models we prefer, in descending priority
MODEL_PREFERENCE = [
    "claude-opus-4.6",
    "claude-sonnet-4.6",
]

MODELS_DOC_PATH = (
    Path(__file__).resolve().parent.parent / ".agents" / "docs" / "COPILOT_MODELS.md"
)


async def _wait_for_copilot(base_url: str, timeout: int) -> None:
    """Poll copilot-api until it responds or timeout expires."""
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
    """Fetch the model list from copilot-api and save to docs."""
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

    Uses MODEL_PREFERENCE order first, then falls back to the configured
    default if it exists in the list.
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
    config = load_config()
    setup_logging(config)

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

        # Stream copilot-api logs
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

    # Set up Slack adapter if tokens are present
    adapter = None
    slack_bot_token = os.environ.get("SLACK_BOT_TOKEN")
    slack_app_token = os.environ.get("SLACK_APP_TOKEN")
    if slack_bot_token and slack_app_token:
        respond_to = {EventType(e) for e in config.channel.respond_to}
        adapter = SlackAdapter(
            bot_token=slack_bot_token,
            app_token=slack_app_token,
            respond_to=respond_to,
        )

    # Initialize thread manager with the proxy URL
    app.state.thread_manager = ThreadManager(
        model=model,
        api_base=api_base,
        adapter=adapter,
    )

    # Start adapter after ThreadManager so it can push events
    if adapter:
        await adapter.start(app.state.thread_manager)
        logger.info("slack_adapter_started")

    logger.info(
        "server_started",
        model=model,
        api_base=api_base or "direct",
        slack=adapter is not None,
    )

    yield

    # Shutdown
    if adapter:
        await adapter.stop()
    await app.state.thread_manager.shutdown()

    if process is not None:
        process.send_signal(signal.SIGTERM)
        try:
            await asyncio.wait_for(process.wait(), timeout=5)
        except TimeoutError:
            process.kill()

    for task in tasks:
        task.cancel()


app = FastAPI(lifespan=lifespan)
app.include_router(router)
app.include_router(hooks_router)
app.include_router(openai_router)


@app.get("/")
async def root():
    return {"message": "Hello, World!"}
