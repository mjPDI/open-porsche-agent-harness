import asyncio
import os
import signal
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI

from .logger import setup_logging
from .routes import hooks_router, router
from .thread import ThreadManager

logger = structlog.get_logger()

COPILOT_API_DIR = Path(__file__).resolve().parent.parent / "copilot-api"


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()

    # Initialize thread manager
    app.state.thread_manager = ThreadManager()

    # Start copilot-api as a background process (skip in test mode)
    process = None
    tasks = []
    if not os.environ.get("SKIP_COPILOT_API"):
        process = await asyncio.create_subprocess_exec(
            "node",
            "dist/main.js",
            "start",
            cwd=COPILOT_API_DIR,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        app.state.copilot_process = process

        # Stream copilot-api logs to stdout/stderr
        async def pipe_output(stream, prefix: str):
            async for line in stream:
                logger.info(
                    "copilot_api", stream=prefix, message=line.decode().rstrip()
                )

        tasks = [
            asyncio.create_task(pipe_output(process.stdout, "out")),
            asyncio.create_task(pipe_output(process.stderr, "err")),
        ]

    yield

    # Shutdown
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


@app.get("/")
async def root():
    return {"message": "Hello, World!"}
