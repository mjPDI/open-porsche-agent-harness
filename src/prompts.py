from __future__ import annotations

from .events import Event, EventType

SYSTEM_PROMPTS: dict[EventType, str] = {
    EventType.MESSAGE: (
        "You are a helpful assistant. Respond conversationally to the user."
    ),
    EventType.CRON_RESULT: (
        "A scheduled job has completed. You are receiving its output.\n"
        "1. Summarize what happened.\n"
        "2. Identify any anomalies or failures.\n"
        "3. Decide on next steps — should something be retried, escalated, "
        "or is everything nominal?\n"
        "Be concise and actionable."
    ),
    EventType.ERROR: (
        "An error has occurred in the system.\n"
        "1. Diagnose the likely root cause.\n"
        "2. Suggest concrete recovery steps.\n"
        "3. Indicate the severity (recoverable / needs-attention / critical)."
    ),
    EventType.SYSTEM_ALERT: (
        "A system event requires your attention.\n"
        "Triage the alert by severity, summarize what happened, and "
        "recommend any immediate actions."
    ),
    EventType.APPROVAL: "This is an approval event. No action needed.",
}


def format_event_as_system_instruction(event: Event) -> str:
    """Convert structured event data into a natural-language prompt for the LLM.

    This is injected as a user message but represents a system-level instruction.
    The agent should process this context internally and respond to the user
    naturally — it must NOT echo the event structure, metadata, or the fact
    that it received a system instruction back to the user.
    """
    match event.type:
        case EventType.MESSAGE:
            return event.data["content"]
        case EventType.CRON_RESULT:
            return (
                f"**Cron job:** {event.data['job_name']}\n"
                f"**Status:** {event.data['status']}\n"
                f"**Output:**\n```\n{event.data['output']}\n```"
            )
        case EventType.ERROR:
            ctx = event.data.get("context") or "No additional context."
            return f"**Error:** {event.data['error']}\n**Context:** {ctx}"
        case EventType.SYSTEM_ALERT:
            return f"**[{event.data['severity'].upper()}]** {event.data['alert']}"
        case EventType.APPROVAL:
            return "Approval event received. No LLM processing required."
