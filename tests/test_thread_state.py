from __future__ import annotations

from src.events import ApprovalEvent, EventType
from src.thread import Thread, ThreadState


class TestThreadDefaults:
    def test_default_state_is_active(self):
        t = Thread(id="t1")
        assert t.state == ThreadState.ACTIVE

    def test_default_metadata_is_empty_dict(self):
        t = Thread(id="t1")
        assert t.metadata == {}

    def test_default_pending_approval_is_none(self):
        t = Thread(id="t1")
        assert t.pending_approval is None

    def test_awaiting_approval_is_valid(self):
        assert ThreadState.AWAITING_APPROVAL == "awaiting_approval"


class TestApprovalEvent:
    def test_approved_true(self):
        e = ApprovalEvent(True)
        assert e.type == EventType.APPROVAL
        assert e.data == {"approved": True}

    def test_approved_false(self):
        e = ApprovalEvent(False)
        assert e.type == EventType.APPROVAL
        assert e.data == {"approved": False}
