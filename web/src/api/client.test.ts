import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import {
  getStatus,
  getThreads,
  getThread,
  createThread,
  deleteThread,
  sendMessage,
  getWorkflow,
  submitGate,
  getSkills,
  getSkill,
  getMCPServers,
  getMCPTools,
} from "./client";
import {
  mockStatus,
  mockThread,
  mockThreadResponse,
  mockSkill,
  mockSkillDetail,
} from "../test/mocks";

describe("API client", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  function mockFetchResponse(data: unknown, status = 200) {
    vi.mocked(fetch).mockResolvedValueOnce(
      new Response(JSON.stringify(data), {
        status,
        statusText: status === 200 ? "OK" : "Error",
        headers: { "Content-Type": "application/json" },
      }),
    );
  }

  function mockFetchErrorResponse(status = 404, body = "Not Found") {
    vi.mocked(fetch).mockResolvedValueOnce(
      new Response(body, {
        status,
        statusText: "Not Found",
        headers: { "Content-Type": "text/plain" },
      }),
    );
  }

  // ── URL construction ──────────────────────────────────────────────────

  it("constructs correct URL for getStatus", async () => {
    mockFetchResponse(mockStatus());
    await getStatus();

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/status"),
      expect.any(Object),
    );
  });

  it("constructs correct URL for getThreads", async () => {
    mockFetchResponse({ threads: [mockThread()] });
    await getThreads();

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/threads"),
      expect.any(Object),
    );
  });

  it("constructs correct URL for getThread with ID", async () => {
    mockFetchResponse(mockThread());
    await getThread("abc-123");

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/threads/abc-123"),
      expect.any(Object),
    );
  });

  it("constructs correct URL for getSkills", async () => {
    mockFetchResponse({ skills: [mockSkill()] });
    await getSkills();

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/skills"),
      expect.any(Object),
    );
  });

  it("constructs correct URL for getSkill with name", async () => {
    mockFetchResponse(mockSkillDetail());
    await getSkill("standup-summarizer");

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/skills/standup-summarizer"),
      expect.any(Object),
    );
  });

  it("constructs correct URL for getWorkflow", async () => {
    mockFetchResponse({ active: false, stages: [] });
    await getWorkflow("thread-xyz");

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/threads/thread-xyz/workflow"),
      expect.any(Object),
    );
  });

  it("constructs correct URL for getMCPServers", async () => {
    mockFetchResponse({ servers: [] });
    await getMCPServers();

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/mcp/servers"),
      expect.any(Object),
    );
  });

  it("constructs correct URL for getMCPTools", async () => {
    mockFetchResponse({ tools: [] });
    await getMCPTools("confluence");

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/mcp/servers/confluence/tools"),
      expect.any(Object),
    );
  });

  // ── HTTP methods ──────────────────────────────────────────────────────

  it("uses POST method for createThread", async () => {
    mockFetchResponse(mockThreadResponse());
    await createThread({ content: "Hello" });

    expect(fetch).toHaveBeenCalledWith(
      expect.any(String),
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("uses DELETE method for deleteThread", async () => {
    mockFetchResponse(mockThreadResponse());
    await deleteThread("thread-to-delete");

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/threads/thread-to-delete"),
      expect.objectContaining({ method: "DELETE" }),
    );
  });

  it("uses POST method for sendMessage", async () => {
    mockFetchResponse(mockThreadResponse());
    await sendMessage("thread-1", { content: "Hello there" });

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/threads/thread-1/message"),
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("uses POST method for submitGate", async () => {
    mockFetchResponse({ active: true, stages: [] });
    await submitGate("thread-1", { option: "approve" });

    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/threads/thread-1/advance"),
      expect.objectContaining({ method: "POST" }),
    );
  });

  // ── Request body ──────────────────────────────────────────────────────

  it("sends JSON body for POST requests (createThread)", async () => {
    mockFetchResponse(mockThreadResponse());
    await createThread({
      content: "New thread content",
      skill: "standup-summarizer",
    });

    const callArgs = vi.mocked(fetch).mock.calls[0];
    const init = callArgs[1] as RequestInit;
    expect(init.body).toBe(
      JSON.stringify({
        content: "New thread content",
        skill: "standup-summarizer",
      }),
    );
  });

  it("sends JSON body for submitGate", async () => {
    mockFetchResponse({ active: true, stages: [] });
    await submitGate("thread-1", { option: "approve", message: "Looks good" });

    const callArgs = vi.mocked(fetch).mock.calls[0];
    const init = callArgs[1] as RequestInit;
    expect(init.body).toBe(
      JSON.stringify({ option: "approve", message: "Looks good" }),
    );
  });

  it("sets Content-Type header to application/json", async () => {
    mockFetchResponse(mockStatus());
    await getStatus();

    const callArgs = vi.mocked(fetch).mock.calls[0];
    const init = callArgs[1] as RequestInit;
    const headers = init.headers as Record<string, string>;
    expect(headers["Content-Type"]).toBe("application/json");
  });

  // ── Error handling ────────────────────────────────────────────────────

  it("handles 404 responses with appropriate error", async () => {
    mockFetchErrorResponse(404, "Thread not found");

    await expect(getThread("nonexistent")).rejects.toThrow(/404/);
  });

  it("handles 500 responses with error details", async () => {
    mockFetchErrorResponse(500, "Internal Server Error");

    await expect(getStatus()).rejects.toThrow(/500/);
  });

  it("handles network errors", async () => {
    vi.mocked(fetch).mockRejectedValueOnce(new TypeError("Failed to fetch"));

    await expect(getStatus()).rejects.toThrow(/Failed to fetch/);
  });

  // ── Response parsing ──────────────────────────────────────────────────

  it("returns parsed JSON for successful requests", async () => {
    const status = mockStatus({ model: "test-model" });
    mockFetchResponse(status);

    const result = await getStatus();
    expect(result.model).toBe("test-model");
  });

  it("returns parsed response for deleteThread", async () => {
    mockFetchResponse(mockThreadResponse({ thread_id: "thread-1" }));

    const result = await deleteThread("thread-1");
    expect(result.thread_id).toBe("thread-1");
  });
});
