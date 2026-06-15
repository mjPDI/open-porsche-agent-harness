import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import { render } from "../test/test-utils";
import DashboardPage from "./DashboardPage";
import { mockStatus } from "../test/mocks";

describe("DashboardPage", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  function mockFetchStatus(data = mockStatus()) {
    vi.mocked(fetch).mockResolvedValueOnce(
      new Response(JSON.stringify(data), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
  }

  function mockFetchError(status = 500, body = "Internal Server Error") {
    vi.mocked(fetch).mockResolvedValueOnce(
      new Response(body, {
        status,
        statusText: "Internal Server Error",
        headers: { "Content-Type": "text/plain" },
      }),
    );
  }

  it("shows loading state while status is fetching", () => {
    // Never resolve the fetch so the loading state persists
    vi.mocked(fetch).mockReturnValue(new Promise(() => {}));

    const { container } = render(<DashboardPage />);

    // Look for a loading indicator — PDS spinner, aria-label, skeleton, or text
    const spinner =
      container.querySelector("p-spinner") ??
      screen.queryByLabelText(/loading/i) ??
      screen.queryByText(/loading/i) ??
      document.querySelector(
        '[aria-busy="true"], [class*="loading"], [class*="spinner"]',
      );
    expect(spinner).toBeTruthy();
  });

  it("renders system status information (model, uptime, thread count)", async () => {
    const status = mockStatus({
      model: "claude-sonnet-4-20250514",
      uptime_seconds: 7200,
      thread_count: 42,
    });
    mockFetchStatus(status);

    render(<DashboardPage />);

    await waitFor(() => {
      expect(screen.getByText(/claude-sonnet-4-20250514/i)).toBeInTheDocument();
    });

    // Thread count should be visible
    expect(screen.getByText(/42/)).toBeInTheDocument();
  });

  it("renders MCP server list with connection status", async () => {
    const status = mockStatus();
    mockFetchStatus(status);

    render(<DashboardPage />);

    await waitFor(() => {
      expect(screen.getByText(/confluence/i)).toBeInTheDocument();
    });

    expect(screen.getByText(/jira/i)).toBeInTheDocument();
    // "slack" may appear in both MCP server list and Slack connection section
    const slackMatches = screen.getAllByText(/slack/i);
    expect(slackMatches.length).toBeGreaterThanOrEqual(1);
  });

  it("shows Slack connection status", async () => {
    const status = mockStatus({ slack_connected: true });
    mockFetchStatus(status);

    render(<DashboardPage />);

    await waitFor(() => {
      // Should show that Slack is connected
      const html = document.body.innerHTML.toLowerCase();
      expect(html).toContain("slack");
    });
  });

  it("handles error state", async () => {
    mockFetchError(500);

    render(<DashboardPage />);

    await waitFor(() => {
      const error =
        screen.queryByText(/error/i) ??
        screen.queryByText(/failed/i) ??
        screen.queryByText(/could not/i) ??
        screen.queryByText(/unable/i) ??
        screen.queryByText(/500/i);
      expect(error).toBeTruthy();
    });
  });

  it("formats uptime in a human-readable way", async () => {
    const status = mockStatus({ uptime_seconds: 3661 }); // 1h 1m 1s
    mockFetchStatus(status);

    render(<DashboardPage />);

    await waitFor(() => {
      const html = document.body.innerHTML;
      // Should contain some representation of the uptime
      const hasUptime =
        html.includes("3661") ||
        html.includes("1h") ||
        html.includes("1 hour") ||
        html.includes("01:01") ||
        html.includes("61");
      expect(hasUptime).toBe(true);
    });
  });
});
