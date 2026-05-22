from dataclasses import dataclass

import pytest

from src.tools import STATIC_TOOLS, ToolDefinition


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
