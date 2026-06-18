import type {
  StatusResponse,
  MCPServerStatus,
  ThreadInfo,
  ThreadResponse,
  ThreadMessage,
  DisplayMessage,
  WorkflowResponse,
  StageDetail,
  GateOption,
  GateInfo,
  SkillSummary,
  SkillDetail,
  ContextItemSummary,
  ThreadContextItem,
  ContextGroupSummary,
  ContextGroupDetail,
  SearchResult,
} from "../api/types";

// ── Helpers ──────────────────────────────────────────────────────────────────

function iso(offsetMinutes = 0): string {
  return new Date(Date.now() + offsetMinutes * 60_000).toISOString();
}

// ── Status ───────────────────────────────────────────────────────────────────

export function mockMCPServer(
  overrides?: Partial<MCPServerStatus>,
): MCPServerStatus {
  return {
    name: "confluence",
    connected: true,
    tool_count: 5,
    ...overrides,
  };
}

export function mockStatus(
  overrides?: Partial<StatusResponse>,
): StatusResponse {
  return {
    status: "ok",
    uptime_seconds: 3600,
    model: "claude-sonnet-4-20250514",
    thread_count: 12,
    mcp_servers: [
      mockMCPServer({ name: "confluence", connected: true, tool_count: 5 }),
      mockMCPServer({ name: "jira", connected: true, tool_count: 8 }),
      mockMCPServer({ name: "slack", connected: false, tool_count: 0 }),
    ],
    slack_connected: true,
    channel_enabled: true,
    ...overrides,
  };
}

// ── Threads ──────────────────────────────────────────────────────────────────

export function mockThread(overrides?: Partial<ThreadInfo>): ThreadInfo {
  return {
    id: "thread-001",
    channel_type: "HTTP_API",
    channel_ref: null,
    state: "idle",
    metadata: null,
    created_at: iso(-60),
    message_count: 5,
    ...overrides,
  };
}

export function mockMessage(overrides?: Partial<ThreadMessage>): ThreadMessage {
  return {
    role: "user",
    content: "Hello, can you help me?",
    timestamp: iso(-10),
    ...overrides,
  };
}

let _displayMsgCounter = 0;
export function mockDisplayMessage(
  overrides?: Partial<DisplayMessage>,
): DisplayMessage {
  return {
    id: `mock_${++_displayMsgCounter}`,
    role: "user",
    content: "Hello, can you help me?",
    isStreaming: false,
    ...overrides,
  };
}

export function mockThreadResponse(
  overrides?: Partial<ThreadResponse>,
): ThreadResponse {
  return {
    thread_id: "thread-001",
    ...overrides,
  };
}

// ── Gate ─────────────────────────────────────────────────────────────────────

export function mockGateOption(overrides?: Partial<GateOption>): GateOption {
  return {
    label: "Approve",
    value: "approve",
    next: "done",
    requires_input: false,
    ...overrides,
  };
}

export function mockGateInfo(overrides?: Partial<GateInfo>): GateInfo {
  return {
    prompt: "Please review the summary and choose an action.",
    options: [
      mockGateOption({
        label: "Approve",
        value: "approve",
        next: "done",
        requires_input: false,
      }),
      mockGateOption({
        label: "Request changes",
        value: "request_changes",
        next: "publish",
        requires_input: true,
      }),
      mockGateOption({
        label: "Reject",
        value: "reject",
        next: "done",
        requires_input: false,
      }),
    ],
    ...overrides,
  };
}

// ── Workflow ─────────────────────────────────────────────────────────────────

export function mockStage(overrides?: Partial<StageDetail>): StageDetail {
  return {
    name: "summarize",
    status: "pending",
    started_at: null,
    completed_at: null,
    summary: null,
    gate: null,
    ...overrides,
  };
}

export function mockWorkflow(
  overrides?: Partial<WorkflowResponse>,
): WorkflowResponse {
  return {
    active: true,
    skill: "standup-summarizer",
    stage: "publish",
    stage_index: 1,
    started_at: iso(-30),
    stages: [
      mockStage({
        name: "summarize",
        status: "completed",
        started_at: iso(-30),
        completed_at: iso(-20),
        summary: "Meeting summary generated.",
        gate: null,
      }),
      mockStage({
        name: "publish",
        status: "at_gate",
        started_at: iso(-20),
        completed_at: null,
        summary: null,
        gate: mockGateInfo(),
      }),
      mockStage({
        name: "done",
        status: "pending",
        started_at: null,
        completed_at: null,
        summary: null,
        gate: null,
      }),
    ],
    recent_runs: [],
    ...overrides,
  };
}

export function mockInactiveWorkflow(): WorkflowResponse {
  return {
    active: false,
    skill: null,
    stage: null,
    stage_index: null,
    started_at: null,
    stages: [],
    recent_runs: [],
  };
}

// ── Skills ───────────────────────────────────────────────────────────────────

export function mockSkill(overrides?: Partial<SkillSummary>): SkillSummary {
  return {
    name: "standup-summarizer",
    description:
      "Summarizes standup meeting transcripts and publishes to Confluence.",
    has_stages: true,
    ...overrides,
  };
}

// ── Context ─────────────────────────────────────────────────────────────────

export function mockContextItemSummary(
  overrides?: Partial<ContextItemSummary>,
): ContextItemSummary {
  return {
    id: "ctx-001",
    kind: "transcript",
    label: "Standup 2026-06-11",
    content_length: 2150,
    group_id: null,
    group_name: null,
    source: "manual",
    created_at: iso(-60),
    ...overrides,
  };
}

export function mockThreadContextItem(
  overrides?: Partial<ThreadContextItem>,
): ThreadContextItem {
  return {
    id: "ctx-001",
    kind: "transcript",
    label: "Standup 2026-06-11",
    content: "Alice: worked on VPPA-42\nBob: blocked on API key",
    source: "manual",
    created_at: iso(-60),
    attached_at: iso(-30),
    ...overrides,
  };
}

export function mockSkillDetail(overrides?: Partial<SkillDetail>): SkillDetail {
  return {
    name: "standup-summarizer",
    description:
      "Summarizes standup meeting transcripts and publishes to Confluence.",
    has_stages: true,
    instructions:
      "Read the latest transcript, produce a structured standup summary, and publish to team space.",
    stages: {
      summarize: { description: "Generate summary from transcript" },
      publish: { description: "Publish to Confluence" },
    },
    ...overrides,
  };
}

// ── Context Groups ──────────────────────────────────────────────────────

export function mockContextGroupSummary(
  overrides?: Partial<ContextGroupSummary>,
): ContextGroupSummary {
  return {
    id: "grp-001",
    name: "Sprint 42 Standups",
    description: "All standup transcripts for sprint 42",
    item_count: 3,
    created_at: iso(-120),
    updated_at: iso(-30),
    ...overrides,
  };
}

export function mockContextGroupDetail(
  overrides?: Partial<ContextGroupDetail>,
): ContextGroupDetail {
  return {
    id: "grp-001",
    name: "Sprint 42 Standups",
    description: "All standup transcripts for sprint 42",
    items: [
      mockContextItemSummary({ id: "ctx-001", label: "Standup Mon" }),
      mockContextItemSummary({ id: "ctx-002", label: "Standup Tue" }),
      mockContextItemSummary({ id: "ctx-003", label: "Standup Wed" }),
    ],
    created_at: iso(-120),
    updated_at: iso(-30),
    ...overrides,
  };
}

export function mockSearchResult(
  overrides?: Partial<SearchResult>,
): SearchResult {
  return {
    id: "ctx-001",
    kind: "transcript",
    label: "Standup 2026-06-11",
    group_name: "Sprint 42 Standups",
    content_length: 2150,
    snippet: "Alice: worked on VPPA-42...",
    created_at: iso(-60),
    ...overrides,
  };
}
