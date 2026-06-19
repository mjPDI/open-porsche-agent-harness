import type {
  StatusResponse,
  ThreadInfo,
  ThreadResponse,
  ThreadMessage,
  WorkflowResponse,
  SkillCancelledResponse,
  SkillCompletedResponse,
  SkillRun,
  SkillSummary,
  SkillDetail,
  MCPServer,
  MCPTool,
  ThreadServersResponse,
  ContextItem,
  ContextItemSummary,
  ThreadContextResponse,
  ContextGroupSummary,
  ContextGroupDetail,
  SearchResponse,
} from "./types";

function apiBase(path: string): string {
  const clean = path.startsWith("/") ? path : `/${path}`;
  return `/harness-api-v1${clean}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = apiBase(path);
  const res = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
  });

  if (!res.ok) {
    const body = await res.text().catch(() => "");
    throw new Error(`API ${res.status}: ${res.statusText} — ${body}`);
  }

  // Handle 204 No Content
  if (res.status === 204) {
    return undefined as T;
  }

  return res.json() as Promise<T>;
}

// ── Status ──────────────────────────────────────────────────────────────────

export function getStatus(): Promise<StatusResponse> {
  return request<StatusResponse>("/status");
}

// ── Threads ─────────────────────────────────────────────────────────────────

export function getThreads(): Promise<{ threads: ThreadInfo[] }> {
  return request<{ threads: ThreadInfo[] }>("/threads");
}

export function getThread(id: string): Promise<ThreadInfo> {
  return request<ThreadInfo>(`/threads/${id}`);
}

export function getHistory(threadId: string): Promise<ThreadMessage[]> {
  return request<ThreadMessage[]>(`/threads/${threadId}/history`);
}

export function createThread(body: {
  content: string;
  skill?: string;
}): Promise<ThreadResponse> {
  return request<ThreadResponse>("/threads", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function deleteThread(id: string): Promise<ThreadResponse> {
  return request<ThreadResponse>(`/threads/${id}`, { method: "DELETE" });
}

export function sendMessage(
  threadId: string,
  body: { content: string; context_ids?: string[] },
): Promise<ThreadResponse> {
  return request<ThreadResponse>(`/threads/${threadId}/message`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

// ── Workflow ────────────────────────────────────────────────────────────────

export function getWorkflow(threadId: string): Promise<WorkflowResponse> {
  return request<WorkflowResponse>(`/threads/${threadId}/workflow`);
}

export async function submitGate(
  threadId: string,
  body: { option: string; message?: string },
): Promise<WorkflowResponse> {
  return request<WorkflowResponse>(`/threads/${threadId}/advance`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

// ── Skill Activation ────────────────────────────────────────────────────

export function activateSkill(
  threadId: string,
  skill: string,
): Promise<WorkflowResponse> {
  return request<WorkflowResponse>(`/threads/${threadId}/skill`, {
    method: "POST",
    body: JSON.stringify({ skill }),
  });
}

export function deactivateSkill(
  threadId: string,
): Promise<SkillCancelledResponse> {
  return request<SkillCancelledResponse>(`/threads/${threadId}/skill`, {
    method: "DELETE",
  });
}

export async function completeSkill(
  threadId: string,
  body?: { approved?: boolean; feedback?: string },
): Promise<SkillCompletedResponse> {
  return request<SkillCompletedResponse>(
    `/threads/${threadId}/skill/complete`,
    {
      method: "POST",
      body: body ? JSON.stringify(body) : undefined,
    },
  );
}

export function getSkillRuns(threadId: string): Promise<{ runs: SkillRun[] }> {
  return request<{ runs: SkillRun[] }>(`/threads/${threadId}/skill-runs`);
}

// ── Skills ──────────────────────────────────────────────────────────────────

export function getSkills(): Promise<{ skills: SkillSummary[] }> {
  return request<{ skills: SkillSummary[] }>("/skills");
}

export function getSkill(name: string): Promise<SkillDetail> {
  return request<SkillDetail>(`/skills/${name}`);
}

// ── MCP ─────────────────────────────────────────────────────────────────────

export function getMCPServers(): Promise<{ servers: MCPServer[] }> {
  return request<{ servers: MCPServer[] }>("/mcp/servers");
}

export function getMCPTools(serverName: string): Promise<{ tools: MCPTool[] }> {
  return request<{ tools: MCPTool[] }>(`/mcp/servers/${serverName}/tools`);
}

// ── Thread MCP Servers ──────────────────────────────────────────────────────

export function getThreadServers(
  threadId: string,
): Promise<ThreadServersResponse> {
  return request<ThreadServersResponse>(`/threads/${threadId}/servers`);
}

export function setThreadServers(
  threadId: string,
  servers: string[],
): Promise<ThreadServersResponse> {
  return request<ThreadServersResponse>(`/threads/${threadId}/servers`, {
    method: "PUT",
    body: JSON.stringify({ servers }),
  });
}

// ── Context ────────────────────────────────────────────────────────────────

export function getContextItems(filters?: {
  kind?: string;
  group_id?: string | null;
}): Promise<{ items: ContextItemSummary[] }> {
  const params = new URLSearchParams();
  if (filters?.kind) params.set("kind", filters.kind);
  if (filters?.group_id !== undefined) {
    // null means "ungrouped items only" — backend expects the literal string "null"
    params.set(
      "group_id",
      filters.group_id === null ? "__none__" : filters.group_id,
    );
  }
  const qs = params.toString();
  return request<{ items: ContextItemSummary[] }>(
    `/context${qs ? `?${qs}` : ""}`,
  );
}

export function getContextItem(id: string): Promise<ContextItem> {
  return request<ContextItem>(`/context/${id}`);
}

export function createContextItem(body: {
  kind: string;
  label: string;
  content: string;
  source?: string;
  group_id?: string;
}): Promise<ContextItem> {
  return request<ContextItem>("/context", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function deleteContextItem(id: string): Promise<void> {
  return request<void>(`/context/${id}`, { method: "DELETE" });
}

// ── Thread Context ─────────────────────────────────────────────────────────

export function getThreadContext(
  threadId: string,
): Promise<ThreadContextResponse> {
  return request<ThreadContextResponse>(`/threads/${threadId}/context`);
}

export function setThreadContext(
  threadId: string,
  contextIds: string[],
): Promise<{ thread_id: string; context_ids: string[] }> {
  return request<{ thread_id: string; context_ids: string[] }>(
    `/threads/${threadId}/context`,
    {
      method: "PUT",
      body: JSON.stringify({ context_ids: contextIds }),
    },
  );
}

// ── Context Groups ────────────────────────────────────────────────────────

export function getContextGroups(): Promise<{ groups: ContextGroupSummary[] }> {
  return request<{ groups: ContextGroupSummary[] }>("/context/groups");
}

export function getContextGroup(id: string): Promise<ContextGroupDetail> {
  return request<ContextGroupDetail>(`/context/groups/${id}`);
}

export function createContextGroup(body: {
  name: string;
  description?: string;
}): Promise<ContextGroupDetail> {
  return request<ContextGroupDetail>("/context/groups", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function updateContextGroup(
  id: string,
  body: { name?: string; description?: string },
): Promise<ContextGroupDetail> {
  return request<ContextGroupDetail>(`/context/groups/${id}`, {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export function deleteContextGroup(id: string): Promise<void> {
  return request<void>(`/context/groups/${id}`, { method: "DELETE" });
}

// ── Context Search ────────────────────────────────────────────────────────

export function searchContext(params: {
  q: string;
  kind?: string;
  group_id?: string;
  after?: string;
  before?: string;
  limit?: number;
}): Promise<SearchResponse> {
  const qs = new URLSearchParams();
  qs.set("q", params.q);
  if (params.kind) qs.set("kind", params.kind);
  if (params.group_id) qs.set("group_id", params.group_id);
  if (params.after) qs.set("after", params.after);
  if (params.before) qs.set("before", params.before);
  if (params.limit) qs.set("limit", String(params.limit));
  return request<SearchResponse>(`/context/search?${qs.toString()}`);
}

// ── Context Item Update ───────────────────────────────────────────────────

export function updateContextItem(
  id: string,
  body: { label?: string; group_id?: string | null },
): Promise<ContextItem> {
  return request<ContextItem>(`/context/${id}`, {
    method: "PUT",
    body: JSON.stringify(body),
  });
}
