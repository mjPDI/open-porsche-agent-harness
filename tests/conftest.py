import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

from src.config import PROJECT_ROOT
from src.tools import STATIC_TOOLS, ToolDefinition

TEST_LOG_DIR = PROJECT_ROOT / "logs" / "test"


def pytest_sessionstart(session):
    """Clear test log files at the start of each test run."""
    if TEST_LOG_DIR.exists():
        shutil.rmtree(TEST_LOG_DIR)
    TEST_LOG_DIR.mkdir(parents=True, exist_ok=True)


@pytest.fixture(autouse=True)
def _suppress_logging_for_unit_tests(request):
    """Suppress service log output for unit tests.

    Integration tests boot the real service which configures logging
    via setup_logging(). Unit tests that call service internals directly
    (e.g. _drain_queue) should not write to those log handlers.

    This fixture is skipped for integration tests (tests/integration/)
    since those are meant to produce service logs.
    """
    if "integration" in str(request.fspath):
        yield
        return

    root = logging.getLogger()
    original_handlers = root.handlers[:]
    original_level = root.level
    root.handlers.clear()
    root.addHandler(logging.NullHandler())
    root.setLevel(logging.CRITICAL)
    yield
    root.handlers = original_handlers
    root.setLevel(original_level)


@dataclass
class FakeFunction:
    name: str
    arguments: str


@dataclass
class FakeToolCall:
    id: str
    function: FakeFunction


@pytest.fixture
def register_tool():
    """Add a tool to STATIC_TOOLS for the test, remove it after."""
    added = []

    def _register(name, handler, description="", parameters=None):
        t = ToolDefinition(
            name=name,
            description=description,
            parameters=parameters or {},
            handler=handler,
        )
        STATIC_TOOLS.append(t)
        added.append(t)
        return t

    yield _register

    for t in added:
        STATIC_TOOLS.remove(t)
