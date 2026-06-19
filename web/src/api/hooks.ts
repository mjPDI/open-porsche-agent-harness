import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import * as api from "./client";

// ── Status ──────────────────────────────────────────────────────────────────

export function useStatus() {
  return useQuery({
    queryKey: ["status"],
    queryFn: api.getStatus,
  });
}

// ── Threads ─────────────────────────────────────────────────────────────────

export function useThreads() {
  return useQuery({
    queryKey: ["threads"],
    queryFn: api.getThreads,
    select: (data) => data.threads,
  });
}

export function useThread(id: string | undefined) {
  return useQuery({
    queryKey: ["threads", id],
    queryFn: () => api.getThread(id!),
    enabled: !!id,
    refetchInterval: false,
  });
}

export function useHistory(threadId: string | undefined) {
  return useQuery({
    queryKey: ["history", threadId],
    queryFn: () => api.getHistory(threadId!),
    enabled: !!threadId,
    refetchInterval: false,
  });
}

export function useCreateThread() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { content: string; skill?: string }) =>
      api.createThread(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["threads"] });
    },
  });
}

export function useDeleteThread() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.deleteThread(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["threads"] });
    },
  });
}

export function useSendMessage(threadId: string) {
  return useMutation({
    mutationFn: (body: { content: string; context_ids?: string[] }) =>
      api.sendMessage(threadId, body),
    // No onSuccess invalidation — the SSE stream delivers the user
    // message and assistant response in real-time.
  });
}

// ── Workflow ────────────────────────────────────────────────────────────────

export function useWorkflow(threadId: string | undefined) {
  return useQuery({
    queryKey: ["workflow", threadId],
    queryFn: () => api.getWorkflow(threadId!),
    enabled: !!threadId,
    // No polling — workflow updates come via SSE events.
    // This query is only for initial page load seeding.
    refetchInterval: false,
  });
}

export function useSubmitGate(threadId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { option: string; message?: string }) =>
      api.submitGate(threadId, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["workflow", threadId] });
      void qc.invalidateQueries({ queryKey: ["threads", threadId] });
    },
  });
}

// ── Skill Activation ────────────────────────────────────────────────────

export function useActivateSkill(threadId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (skill: string) => api.activateSkill(threadId, skill),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["workflow", threadId] });
      void qc.invalidateQueries({ queryKey: ["threads", threadId] });
      void qc.invalidateQueries({ queryKey: ["history", threadId] });
    },
  });
}

export function useDeactivateSkill(threadId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.deactivateSkill(threadId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["workflow", threadId] });
      void qc.invalidateQueries({ queryKey: ["threads", threadId] });
    },
  });
}

export function useCompleteSkill(threadId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body?: { approved?: boolean; feedback?: string }) =>
      api.completeSkill(threadId, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["workflow", threadId] });
      void qc.invalidateQueries({ queryKey: ["threads", threadId] });
    },
  });
}

export function useSkillRuns(threadId: string | undefined) {
  return useQuery({
    queryKey: ["skill-runs", threadId],
    queryFn: () => api.getSkillRuns(threadId!),
    enabled: !!threadId,
    select: (data) => data.runs,
  });
}

// ── Skills ──────────────────────────────────────────────────────────────────

export function useSkills() {
  return useQuery({
    queryKey: ["skills"],
    queryFn: api.getSkills,
    select: (data) => data.skills,
  });
}

export function useSkill(name: string | undefined) {
  return useQuery({
    queryKey: ["skills", name],
    queryFn: () => api.getSkill(name!),
    enabled: !!name,
  });
}

// ── MCP ─────────────────────────────────────────────────────────────────────

export function useMCPServers() {
  return useQuery({
    queryKey: ["mcp-servers"],
    queryFn: api.getMCPServers,
    select: (data) => data.servers,
  });
}

export function useMCPTools(serverName: string | undefined) {
  return useQuery({
    queryKey: ["mcp-tools", serverName],
    queryFn: () => api.getMCPTools(serverName!),
    enabled: !!serverName,
    select: (data) => data.tools,
  });
}

// ── Thread MCP Servers ──────────────────────────────────────────────────────

export function useThreadServers(threadId: string | undefined) {
  return useQuery({
    queryKey: ["thread-servers", threadId],
    queryFn: () => api.getThreadServers(threadId!),
    enabled: !!threadId,
  });
}

export function useSetThreadServers(threadId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (servers: string[]) => api.setThreadServers(threadId, servers),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["thread-servers", threadId] });
      void qc.invalidateQueries({ queryKey: ["threads", threadId] });
    },
  });
}

// ── Context ────────────────────────────────────────────────────────────────

export function useContextItems(
  filters?: {
    kind?: string;
    group_id?: string | null;
  } | null,
) {
  return useQuery({
    queryKey: ["context-items", filters],
    queryFn: () => api.getContextItems(filters ?? undefined),
    enabled: filters !== null,
    select: (data) => data.items,
  });
}

export function useContextItem(id: string | undefined) {
  return useQuery({
    queryKey: ["context-items", id],
    queryFn: () => api.getContextItem(id!),
    enabled: !!id,
  });
}

export function useCreateContextItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      kind: string;
      label: string;
      content: string;
      source?: string;
      group_id?: string;
    }) => api.createContextItem(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["context-items"] });
      void qc.invalidateQueries({ queryKey: ["context-groups"] });
    },
  });
}

export function useDeleteContextItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.deleteContextItem(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["context-items"] });
    },
  });
}

// ── Thread Context ─────────────────────────────────────────────────────────

export function useThreadContext(threadId: string | undefined) {
  return useQuery({
    queryKey: ["thread-context", threadId],
    queryFn: () => api.getThreadContext(threadId!),
    enabled: !!threadId,
    select: (data) => data.items,
  });
}

export function useSetThreadContext(threadId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (contextIds: string[]) =>
      api.setThreadContext(threadId, contextIds),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["thread-context", threadId] });
      void qc.invalidateQueries({ queryKey: ["threads", threadId] });
    },
  });
}

// ── Context Groups ────────────────────────────────────────────────────────

export function useContextGroups() {
  return useQuery({
    queryKey: ["context-groups"],
    queryFn: api.getContextGroups,
    select: (data) => data.groups,
  });
}

export function useContextGroup(id: string | undefined) {
  return useQuery({
    queryKey: ["context-groups", id],
    queryFn: () => api.getContextGroup(id!),
    enabled: !!id,
  });
}

export function useCreateContextGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; description?: string }) =>
      api.createContextGroup(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["context-groups"] });
    },
  });
}

export function useUpdateContextGroup(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { name?: string; description?: string }) =>
      api.updateContextGroup(id, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["context-groups"] });
      void qc.invalidateQueries({ queryKey: ["context-groups", id] });
    },
  });
}

export function useDeleteContextGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.deleteContextGroup(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["context-groups"] });
      void qc.invalidateQueries({ queryKey: ["context-items"] });
    },
  });
}

// ── Context Search ────────────────────────────────────────────────────────

export function useContextSearch(params: {
  q: string;
  kind?: string;
  group_id?: string;
  after?: string;
  before?: string;
  limit?: number;
}) {
  return useQuery({
    queryKey: ["context-search", params],
    queryFn: () => api.searchContext(params),
    enabled: params.q.length > 0,
  });
}

// ── Context Item Update ───────────────────────────────────────────────────

export function useUpdateContextItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      ...body
    }: {
      id: string;
      label?: string;
      group_id?: string | null;
    }) => api.updateContextItem(id, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["context-items"] });
      void qc.invalidateQueries({ queryKey: ["context-groups"] });
      void qc.invalidateQueries({ queryKey: ["context-search"] });
    },
  });
}
