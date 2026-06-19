// Status
export interface MCPServerStatus {
  name: string;
  connected: boolean;
  tool_count: number;
}

export interface StatusResponse {
  status: string;
  uptime_seconds: number;
  model: string;
  thread_count: number;
  mcp_servers: MCPServerStatus[];
  slack_connected: boolean;
  channel_enabled: boolean;
}

// Threads — matches the actual backend ThreadDetail model in routes.py
export interface ThreadInfo {
  id: string;
  channel_type: string;
  channel_ref: string | null;
  state: string;
  metadata: Record<string, unknown> | null;
  created_at: string;
  message_count: number;
}

// Simple response from POST/DELETE operations
export interface ThreadResponse {
  thread_id: string;
}

export interface ThreadMessage {
  role: string;
  content: string;
  timestamp?: string;
  tool_calls?: unknown[];
  tool_call_id?: string;
  context?: { id: string; kind: string; label: string }[];
}

// Workflow
export interface EdgeOption {
  label: string;
  to: string;
  node_type?: "system" | "user";
}

export interface TraversalEntry {
  node: string;
  status: "pending" | "in_progress" | "in_review" | "completed";
  node_type?: "system" | "user";
  started_at?: string;
  completed_at?: string;
  summary?: string;
  visit: number;
}

export type SkillRunStatus =
  | "started"
  | "completed"
  | "completed_with_issues"
  | "cancelled";

export interface SkillRun {
  id: string;
  skill: string;
  status: SkillRunStatus;
  traversal: TraversalEntry[];
  started_at: string;
  completed_at?: string;
  cancelled_at?: string;
  feedback?: string;
}

export interface WorkflowResponse {
  active: boolean;
  skill?: string;
  current_node?: string;
  happy_path: string[];
  started_at?: string;
  traversal: TraversalEntry[];
  edges: EdgeOption[];
  is_terminal: boolean;
  recent_runs: SkillRun[];
}

export interface WorkflowSSEState {
  active: boolean;
  skill: string;
  current_node: string;
  current_node_type: "system" | "user";
  happy_path: string[];
  traversal: TraversalEntry[];
  edges: EdgeOption[];
  is_terminal: boolean;
}

export interface WorkflowPanelState {
  active: WorkflowSSEState | null;
  recentRuns: SkillRun[];
}

export interface SkillCancelledResponse {
  thread_id: string;
  cancelled: boolean;
}

export interface SkillCompletedResponse {
  thread_id: string;
  completed: boolean;
  approved: boolean;
}

// Skills
export interface SkillSummary {
  name: string;
  description: string;
  has_stages: boolean;
}

export interface SkillDetail {
  name: string;
  description: string;
  has_stages: boolean;
  instructions: string;
  stages: Record<string, unknown> | null;
}

// MCP
export interface MCPServer {
  name: string;
  connected: boolean;
  tool_count: number;
}

export interface MCPTool {
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
}

// Thread-server attachment
export interface ThreadServersResponse {
  thread_id: string;
  servers: string[];
}

// Context items
export interface ContextItemSummary {
  id: string;
  kind: string;
  label: string;
  content_length: number;
  group_id: string | null;
  group_name: string | null;
  source: string | null;
  created_at: string;
}

export interface ContextItem {
  id: string;
  kind: string;
  label: string;
  content: string;
  source: string | null;
  created_at: string;
}

export interface ThreadContextItem {
  id: string;
  kind: string;
  label: string;
  content: string;
  source: string | null;
  created_at: string;
  attached_at: string;
}

export interface ThreadContextResponse {
  thread_id: string;
  items: ThreadContextItem[];
}

// Context groups
export interface ContextGroupSummary {
  id: string | null;
  name: string;
  description: string | null;
  item_count: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface ContextGroupDetail {
  id: string;
  name: string;
  description: string | null;
  items: ContextItemSummary[];
  created_at: string;
  updated_at: string;
}

export interface GroupListResponse {
  groups: ContextGroupSummary[];
}

// Display messages (SSE stream)
export interface DisplayMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  isStreaming: boolean;
  context?: { id: string; kind: string; label: string }[];
}

export interface ToolActivity {
  id: string;
  name: string;
}

// Context search
export interface SearchResult {
  id: string;
  kind: string;
  label: string;
  group_name: string | null;
  content_length: number;
  snippet: string;
  created_at: string;
}

export interface SearchResponse {
  results: SearchResult[];
  total: number;
}
