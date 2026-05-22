import pytest
from conftest import FakeFunction, FakeToolCall

from src.tools import (
    ToolDefinition,
    execute_system_tool_call,
    get_litellm_tools,
    get_tool,
)


class TestToolDefinition:
    def test_to_litellm_format(self):
        t = ToolDefinition(
            name="my_tool",
            description="does stuff",
            parameters={"type": "object", "properties": {"x": {"type": "string"}}},
            handler=lambda: "",
        )
        assert t.to_litellm_format() == {
            "type": "function",
            "function": {
                "name": "my_tool",
                "description": "does stuff",
                "parameters": {
                    "type": "object",
                    "properties": {"x": {"type": "string"}},
                },
            },
        }


class TestGetLitellmTools:
    def test_returns_none_when_empty(self):
        assert get_litellm_tools() is None

    def test_returns_tools(self, register_tool):
        register_tool("a", lambda: "")
        result = get_litellm_tools()
        assert result is not None
        assert len(result) >= 1
        names = [t["function"]["name"] for t in result]
        assert "a" in names


class TestGetTool:
    def test_found(self, register_tool):
        register_tool("echo", lambda msg: msg)
        assert get_tool("echo") is not None
        assert get_tool("echo").name == "echo"

    def test_not_found(self):
        assert get_tool("nonexistent") is None


class TestExecuteToolCall:
    async def test_sync_handler(self, register_tool):
        register_tool("add", lambda a, b: str(a + b))
        tc = FakeToolCall(
            id="tc-1", function=FakeFunction(name="add", arguments='{"a": 1, "b": 2}')
        )
        result = await execute_system_tool_call(tc)
        assert result["role"] == "tool"
        assert result["tool_call_id"] == "tc-1"
        assert result["content"] == "3"

    async def test_async_handler(self, register_tool):
        async def greet(name: str) -> str:
            return f"hi {name}"

        register_tool("greet", greet)
        tc = FakeToolCall(
            id="tc-2",
            function=FakeFunction(name="greet", arguments='{"name": "alice"}'),
        )
        result = await execute_system_tool_call(tc)
        assert result["content"] == "hi alice"

    async def test_unknown_tool(self):
        tc = FakeToolCall(
            id="tc-3", function=FakeFunction(name="missing", arguments="{}")
        )
        result = await execute_system_tool_call(tc)
        assert "unknown tool" in result["content"].lower()

    async def test_bad_json_args(self, register_tool):
        register_tool("x", lambda: "")
        tc = FakeToolCall(
            id="tc-4", function=FakeFunction(name="x", arguments="not json")
        )
        result = await execute_system_tool_call(tc)
        assert "could not parse" in result["content"].lower()

    async def test_handler_exception(self, register_tool):
        def explode():
            raise ValueError("boom")

        register_tool("explode", explode)
        tc = FakeToolCall(
            id="tc-5", function=FakeFunction(name="explode", arguments="{}")
        )
        result = await execute_system_tool_call(tc)
        assert "error executing" in result["content"].lower()
        assert "boom" in result["content"]

    async def test_empty_arguments(self, register_tool):
        register_tool("noop", lambda: "ok")
        tc = FakeToolCall(id="tc-6", function=FakeFunction(name="noop", arguments=""))
        result = await execute_system_tool_call(tc)
        assert result["content"] == "ok"
