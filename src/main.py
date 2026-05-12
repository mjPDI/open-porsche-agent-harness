import asyncio
import signal
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

COPILOT_API_DIR = Path(__file__).resolve().parent.parent / "copilot-api"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Start copilot-api as a background process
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
            print(f"[copilot-api] {prefix}: {line.decode().rstrip()}")

    tasks = [
        asyncio.create_task(pipe_output(process.stdout, "out")),
        asyncio.create_task(pipe_output(process.stderr, "err")),
    ]

    yield

    # Shutdown: terminate the copilot-api process
    process.send_signal(signal.SIGTERM)
    try:
        await asyncio.wait_for(process.wait(), timeout=5)
    except TimeoutError:
        process.kill()

    for task in tasks:
        task.cancel()


app = FastAPI(lifespan=lifespan)


@app.get("/")
async def root():
    return {"message": "Hello, World!"}
