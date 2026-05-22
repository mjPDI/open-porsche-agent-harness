from src.events import (
    CronResultEvent,
    ErrorEvent,
    EventType,
    MessageEvent,
    SystemAlertEvent,
)
from src.prompts import SYSTEM_PROMPTS, format_event_as_system_instruction


class TestSystemPrompts:
    def test_all_event_types_have_prompts(self):
        for et in EventType:
            assert et in SYSTEM_PROMPTS, f"Missing system prompt for {et}"

    def test_prompts_are_nonempty_strings(self):
        for et, prompt in SYSTEM_PROMPTS.items():
            assert isinstance(prompt, str)
            assert len(prompt) > 0


class TestFormatEventAsSystemInstruction:
    def test_message_returns_content_directly(self):
        e = MessageEvent("hello there")
        assert format_event_as_system_instruction(e) == "hello there"

    def test_cron_result_includes_all_fields(self):
        e = CronResultEvent("backup", "success", "done in 2s")
        result = format_event_as_system_instruction(e)
        assert "backup" in result
        assert "success" in result
        assert "done in 2s" in result

    def test_error_includes_error_and_context(self):
        e = ErrorEvent("timeout", "db connection")
        result = format_event_as_system_instruction(e)
        assert "timeout" in result
        assert "db connection" in result

    def test_error_default_context(self):
        e = ErrorEvent("timeout")
        result = format_event_as_system_instruction(e)
        assert "timeout" in result
        assert "No additional context" in result

    def test_system_alert_includes_severity_uppercase(self):
        e = SystemAlertEvent("disk full", "critical")
        result = format_event_as_system_instruction(e)
        assert "CRITICAL" in result
        assert "disk full" in result

    def test_system_alert_default_severity(self):
        e = SystemAlertEvent("check complete")
        result = format_event_as_system_instruction(e)
        assert "INFO" in result
