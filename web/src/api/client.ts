import type {
  StatusResponse,
  ThreadInfo,
  ThreadResponse,
  ThreadMessage,
  WorkflowResponse,
  SkillCancelledResponse,
  SkillSummary,
  SkillDetail,
  MCPServer,
  MCPTool,
  ThreadServersResponse,
  ContextItem,
  ContextItemSummary,
  ThreadContextResponse,
} from "./types";

const isDev = import.meta.env.DEV;

/**
 * Build the base URL for API requests.
 * In dev mode, requests go through the Vite proxy at `/api/*`.
 * In production (served from FastAPI), requests go to the same origin.
 */
function apiBase(path: string): string {
  const clean = path.startsWith("/") ? path : `/${path}`;
  return isDev ? `/api${clean}` : clean;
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
  body: { content: string },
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

export function submitGate(
  threadId: string,
  body: { option: string; message?: string },
): Promise<WorkflowResponse> {
  return request<WorkflowResponse>(`/threads/${threadId}/gate`, {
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

export function getContextItems(
  kind?: string,
): Promise<{ items: ContextItemSummary[] }> {
  const params = kind ? `?kind=${encodeURIComponent(kind)}` : "";
  return request<{ items: ContextItemSummary[] }>(`/context${params}`);
}

export function getContextItem(id: string): Promise<ContextItem> {
  return request<ContextItem>(`/context/${id}`);
}

export function createContextItem(body: {
  kind: string;
  label: string;
  content: string;
  source?: string;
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
