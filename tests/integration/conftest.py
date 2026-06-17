"""
Integration test fixtures.

Provides an async HTTP client backed by the real FastAPI app,
with litellm mocked and copilot-api subprocess skipped.
"""

from dataclasses import dataclass
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from httpx import ASGITransport

# --- Fake LLM response helpers ---


@dataclass
class FakeFunction:
    name: str
    arguments: str


@dataclass
class FakeToolCall:
    id: str
    function: FakeFunction


@dataclass
class FakeMessage:
    content: str | None
    tool_calls: list[FakeToolCall] | None = None


@dataclass
class FakeChoice:
    message: FakeMessage


@dataclass
class FakeResponse:
    choices: list[FakeChoice]


def make_text_response(text: str) -> FakeResponse:
    return FakeResponse(
        choices=[FakeChoice(message=FakeMessage(content=text, tool_calls=None))]
    )


def make_tool_response(
    tool_calls: list[FakeToolCall], content: str | None = None
) -> FakeResponse:
    return FakeResponse(
        choices=[
            FakeChoice(message=FakeMessage(content=content, tool_calls=tool_calls))
        ]
    )


@pytest.fixture
def mock_llm():
    """Mock litellm.acompletion for all integration tests."""
    with patch("src.agent_runloop.litellm.acompletion", new_callable=AsyncMock) as mock:
        mock.return_value = make_text_response("Hello from the agent!")
        yield mock


@pytest.fixture
async def client(mock_llm, monkeypatch, tmp_path):
    """Async HTTP client connected to the real FastAPI app.

    - Skips copilot-api subprocess via SKIP_COPILOT_API env var
    - Redirects logs to tmp_path
    - Mocks litellm.acompletion
    """
    monkeypatch.setenv("SKIP_COPILOT_API", "1")
    monkeypatch.setenv("SQLITE_DB_PATH", ":memory:")
    from src.config import PROJECT_ROOT

    test_log_dir = str(PROJECT_ROOT / "logs" / "test")
    monkeypatch.setenv("LOG_DIR", test_log_dir)
    monkeypatch.setenv("LOG_CONSOLE", "false")

    from src.main import app

    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test/harness-api-v1"
    ) as c:
        # Manually trigger lifespan since ASGITransport doesn't
        async with app.router.lifespan_context(app):
            yield c
