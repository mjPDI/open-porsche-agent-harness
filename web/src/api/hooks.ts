import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import * as api from "./client";

// ── Status ──────────────────────────────────────────────────────────────────

export function useStatus() {
  return useQuery({
    queryKey: ["status"],
    queryFn: api.getStatus,
    refetchInterval: 10_000,
  });
}

// ── Threads ─────────────────────────────────────────────────────────────────

export function useThreads() {
  return useQuery({
    queryKey: ["threads"],
    queryFn: api.getThreads,
    refetchInterval: 5_000,
    select: (data) => data.threads,
  });
}

export function useThread(id: string | undefined) {
  return useQuery({
    queryKey: ["threads", id],
    queryFn: () => api.getThread(id!),
    enabled: !!id,
    refetchInterval: 3_000,
  });
}

export function useHistory(threadId: string | undefined) {
  return useQuery({
    queryKey: ["history", threadId],
    queryFn: () => api.getHistory(threadId!),
    enabled: !!threadId,
    refetchInterval: 3_000,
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
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { content: string }) => api.sendMessage(threadId, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["threads", threadId] });
      void qc.invalidateQueries({ queryKey: ["history", threadId] });
    },
  });
}

// ── Workflow ────────────────────────────────────────────────────────────────

export function useWorkflow(threadId: string | undefined) {
  return useQuery({
    queryKey: ["workflow", threadId],
    queryFn: () => api.getWorkflow(threadId!),
    enabled: !!threadId,
    refetchInterval: (query) => {
      const data = query.state.data;
      return data?.active ? 2_000 : false;
    },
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

export function useContextItems(kind?: string) {
  return useQuery({
    queryKey: ["context-items", kind],
    queryFn: () => api.getContextItems(kind),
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
    }) => api.createContextItem(body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["context-items"] });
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
