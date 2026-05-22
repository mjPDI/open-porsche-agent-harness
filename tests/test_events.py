from src.events import (
    CronResultEvent,
    ErrorEvent,
    EventType,
    MessageEvent,
    SystemAlertEvent,
)


class TestEventType:
    def test_values(self):
        assert EventType.MESSAGE == "message"
        assert EventType.CRON_RESULT == "cron_result"
        assert EventType.ERROR == "error"
        assert EventType.SYSTEM_ALERT == "system_alert"


class TestEvent:
    def test_auto_id_generated(self):
        e = MessageEvent("hi")
        assert isinstance(e.id, str)
        assert len(e.id) == 32  # uuid hex

    def test_auto_timestamp_generated(self):
        e = MessageEvent("hi")
        assert "T" in e.timestamp  # ISO format

    def test_unique_ids(self):
        e1 = MessageEvent("a")
        e2 = MessageEvent("b")
        assert e1.id != e2.id


class TestMessageEvent:
    def test_type_and_data(self):
        e = MessageEvent("hello world")
        assert e.type == EventType.MESSAGE
        assert e.data == {"content": "hello world"}


class TestCronResultEvent:
    def test_type_and_data(self):
        e = CronResultEvent("backup", "success", "completed in 3s")
        assert e.type == EventType.CRON_RESULT
        assert e.data == {
            "job_name": "backup",
            "status": "success",
            "output": "completed in 3s",
        }


class TestErrorEvent:
    def test_type_and_data(self):
        e = ErrorEvent("connection refused", "db timeout")
        assert e.type == EventType.ERROR
        assert e.data == {"error": "connection refused", "context": "db timeout"}

    def test_default_context_is_none(self):
        e = ErrorEvent("boom")
        assert e.data["context"] is None


class TestSystemAlertEvent:
    def test_type_and_data(self):
        e = SystemAlertEvent("CPU at 95%", "warning")
        assert e.type == EventType.SYSTEM_ALERT
        assert e.data == {"alert": "CPU at 95%", "severity": "warning"}

    def test_default_severity(self):
        e = SystemAlertEvent("disk check")
        assert e.data["severity"] == "info"
