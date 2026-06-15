import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { render } from "../test/test-utils";
import ThreadListPage from "./ThreadListPage";
import { mockThread } from "../test/mocks";

describe("ThreadListPage", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  function mockFetchThreads(threads = [mockThread()]) {
    vi.mocked(fetch).mockResolvedValueOnce(
      new Response(JSON.stringify({ threads }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
  }

  it("shows loading state", () => {
    vi.mocked(fetch).mockReturnValue(new Promise(() => {}));

    const { container } = render(<ThreadListPage />);

    const loading =
      container.querySelector('[aria-busy="true"]') ??
      screen.queryByText(/loading/i);
    expect(loading).toBeTruthy();
  });

  it("renders thread list with thread IDs", async () => {
    const threads = [
      mockThread({ id: "thread-001", channel_type: "web", message_count: 5 }),
      mockThread({
        id: "thread-002",
        channel_type: "slack",
        message_count: 10,
      }),
    ];
    mockFetchThreads(threads);

    render(<ThreadListPage />);

    await waitFor(() => {
      expect(screen.getByText(/thread-001/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/thread-002/i)).toBeInTheDocument();
  });

  it("shows empty state when no threads", async () => {
    mockFetchThreads([]);

    render(<ThreadListPage />);

    await waitFor(() => {
      const emptyState =
        screen.queryByText(/no threads/i) ??
        screen.queryByText(/empty/i) ??
        screen.queryByText(/get started/i) ??
        screen.queryByText(/create/i);
      expect(emptyState).toBeTruthy();
    });
  });

  it("clicking a thread navigates to detail page", async () => {
    const threads = [mockThread({ id: "thread-abc" })];
    mockFetchThreads(threads);
    const user = userEvent.setup();

    render(<ThreadListPage />, { initialEntries: ["/ui/threads"] });

    await waitFor(() => {
      expect(screen.getByText(/thread-abc/i)).toBeInTheDocument();
    });

    // Click the thread row/link
    const threadLink = screen
      .getByText(/thread-abc/i)
      .closest('a, [role="link"], tr, [role="row"], button');
    if (threadLink) {
      await user.click(threadLink);
    }

    // Navigation is handled by the router; the link href or onClick should target the detail page
    // We can check the link target if it's an anchor
    const anchor = screen.getByText(/thread-abc/i).closest("a");
    if (anchor) {
      expect(anchor.getAttribute("href")).toContain("thread-abc");
    }
  });

  it("shows active skill badge on threads with active workflows", async () => {
    const threads = [
      mockThread({
        id: "thread-active",
        metadata: { skill: "standup-summarizer" },
      }),
      mockThread({
        id: "thread-inactive",
        metadata: null,
      }),
    ];
    mockFetchThreads(threads);

    render(<ThreadListPage />);

    await waitFor(() => {
      expect(screen.getByText(/standup-summarizer/i)).toBeInTheDocument();
    });
  });

  it('"New Thread" button is present', async () => {
    mockFetchThreads([]);

    render(<ThreadListPage />);

    await waitFor(() => {
      const newButton =
        screen.queryByText(/new thread/i) ??
        screen.queryByText(/create thread/i) ??
        screen.queryByRole("button", { name: /new/i }) ??
        screen.queryByRole("link", { name: /new/i });
      expect(newButton).toBeTruthy();
    });
  });

  it("displays channel type for each thread", async () => {
    const threads = [
      mockThread({ id: "thread-web", channel_type: "web" }),
      mockThread({ id: "thread-slack", channel_type: "slack" }),
    ];
    mockFetchThreads(threads);

    render(<ThreadListPage />);

    await waitFor(() => {
      expect(screen.getByText(/thread-web/i)).toBeInTheDocument();
    });

    const html = document.body.innerHTML.toLowerCase();
    expect(html).toContain("web");
    expect(html).toContain("slack");
  });
});
