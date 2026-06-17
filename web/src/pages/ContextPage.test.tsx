import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { render } from "../test/test-utils";
import ContextPage from "./ContextPage";
import {
  mockContextGroupSummary,
  mockContextGroupDetail,
  mockContextItemSummary,
  mockSearchResult,
} from "../test/mocks";

describe("ContextPage", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  function mockFetchGroups(
    groups = [
      mockContextGroupSummary(),
      mockContextGroupSummary({
        id: "grp-002",
        name: "Jira Tickets",
        item_count: 5,
      }),
    ],
  ) {
    vi.mocked(fetch).mockResolvedValueOnce(
      new Response(JSON.stringify({ groups }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
  }

  function mockFetchGroupDetail(detail = mockContextGroupDetail()) {
    vi.mocked(fetch).mockResolvedValueOnce(
      new Response(JSON.stringify(detail), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
  }

  function mockFetchSearch(
    results = [mockSearchResult()],
    total = results.length,
  ) {
    vi.mocked(fetch).mockResolvedValueOnce(
      new Response(JSON.stringify({ results, total }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
  }

  function mockFetchContextItem(
    item = {
      id: "ctx-001",
      kind: "transcript",
      label: "Standup Mon",
      content: "Alice: worked on VPPA-42\nBob: blocked on API key",
      source: "manual",
      created_at: new Date().toISOString(),
    },
  ) {
    vi.mocked(fetch).mockResolvedValueOnce(
      new Response(JSON.stringify(item), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
  }

  it("shows loading state", () => {
    vi.mocked(fetch).mockReturnValue(new Promise(() => {}));

    const { container } = render(<ContextPage />);

    const loading =
      container.querySelector('[aria-busy="true"]') ??
      screen.queryByText(/loading/i);
    expect(loading).toBeTruthy();
  });

  it("shows empty state when no groups exist", async () => {
    mockFetchGroups([]);

    render(<ContextPage />);

    await waitFor(() => {
      expect(screen.getByText(/no context groups yet/i)).toBeInTheDocument();
    });

    expect(
      screen.getByText(/create your first group/i),
    ).toBeInTheDocument();
  });

  it("renders group list in sidebar", async () => {
    mockFetchGroups();

    render(<ContextPage />);

    await waitFor(() => {
      expect(screen.getByText(/sprint 42 standups/i)).toBeInTheDocument();
    });

    expect(screen.getByText(/jira tickets/i)).toBeInTheDocument();
  });

  it("shows placeholder when no group is selected", async () => {
    mockFetchGroups();

    render(<ContextPage />);

    await waitFor(() => {
      expect(
        screen.getByText(/select a group to view its context items/i),
      ).toBeInTheDocument();
    });
  });

  it("shows group detail when a group is clicked", async () => {
    mockFetchGroups();
    const user = userEvent.setup();

    render(<ContextPage />);

    await waitFor(() => {
      expect(screen.getByText(/sprint 42 standups/i)).toBeInTheDocument();
    });

    // Mock the group detail fetch that will be triggered on click
    mockFetchGroupDetail();

    await user.click(screen.getByText(/sprint 42 standups/i));

    await waitFor(() => {
      expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(
        /sprint 42 standups/i,
      );
    });
  });

  it("displays items within a group detail", async () => {
    mockFetchGroups([mockContextGroupSummary()]);
    const user = userEvent.setup();

    render(<ContextPage />);

    await waitFor(() => {
      expect(screen.getByText(/sprint 42 standups/i)).toBeInTheDocument();
    });

    mockFetchGroupDetail(
      mockContextGroupDetail({
        items: [
          mockContextItemSummary({ id: "ctx-001", label: "Standup Mon" }),
          mockContextItemSummary({ id: "ctx-002", label: "Standup Tue" }),
        ],
      }),
    );

    await user.click(screen.getByText(/sprint 42 standups/i));

    await waitFor(() => {
      expect(screen.getByText(/standup mon/i)).toBeInTheDocument();
      expect(screen.getByText(/standup tue/i)).toBeInTheDocument();
    });
  });

  it("shows new group form when button is clicked", async () => {
    mockFetchGroups();
    const user = userEvent.setup();

    render(<ContextPage />);

    await waitFor(() => {
      expect(screen.getByText(/\+ new group/i)).toBeInTheDocument();
    });

    await user.click(screen.getByText(/\+ new group/i));

    expect(screen.getByPlaceholderText(/group name/i)).toBeInTheDocument();
    expect(
      screen.getByPlaceholderText(/description \(optional\)/i),
    ).toBeInTheDocument();
  });

  it("search filters the sidebar groups", async () => {
    mockFetchGroups([
      mockContextGroupSummary({ id: "grp-001", name: "Sprint 42 Standups" }),
      mockContextGroupSummary({ id: "grp-002", name: "Jira Tickets" }),
    ]);
    const user = userEvent.setup();

    render(<ContextPage />);

    await waitFor(() => {
      expect(screen.getByText(/sprint 42 standups/i)).toBeInTheDocument();
      expect(screen.getByText(/jira tickets/i)).toBeInTheDocument();
    });

    // Mock the search API call that will be triggered
    mockFetchSearch([]);

    await user.type(
      screen.getByPlaceholderText(/search context/i),
      "sprint",
    );

    await waitFor(() => {
      expect(screen.getByText(/sprint 42 standups/i)).toBeInTheDocument();
      expect(screen.queryByText(/jira tickets/i)).not.toBeInTheDocument();
    });
  });

  it("shows search results in detail panel", async () => {
    mockFetchGroups();
    const user = userEvent.setup();

    render(<ContextPage />);

    await waitFor(() => {
      expect(
        screen.getByPlaceholderText(/search context/i),
      ).toBeInTheDocument();
    });

    mockFetchSearch([
      mockSearchResult({
        id: "ctx-005",
        label: "Important meeting notes",
        snippet: "Discussed architecture...",
      }),
    ]);

    await user.type(
      screen.getByPlaceholderText(/search context/i),
      "meeting",
    );

    await waitFor(() => {
      expect(screen.getByText(/search results/i)).toBeInTheDocument();
      expect(screen.getByText(/important meeting notes/i)).toBeInTheDocument();
      expect(screen.getByText(/discussed architecture/i)).toBeInTheDocument();
    });
  });

  it("expands item to show detail when clicked", async () => {
    mockFetchGroups([mockContextGroupSummary()]);
    const user = userEvent.setup();

    render(<ContextPage />);

    await waitFor(() => {
      expect(screen.getByText(/sprint 42 standups/i)).toBeInTheDocument();
    });

    mockFetchGroupDetail(
      mockContextGroupDetail({
        items: [
          mockContextItemSummary({ id: "ctx-001", label: "Standup Mon" }),
        ],
      }),
    );

    await user.click(screen.getByText(/sprint 42 standups/i));

    await waitFor(() => {
      expect(screen.getByText(/standup mon/i)).toBeInTheDocument();
    });

    // Mock the individual item fetch
    mockFetchContextItem();

    await user.click(screen.getByText(/standup mon/i));

    await waitFor(() => {
      expect(
        screen.getByText(/alice: worked on vppa-42/i),
      ).toBeInTheDocument();
    });
  });

  it("hides uncategorized group when it has no items", async () => {
    mockFetchGroups([
      mockContextGroupSummary({ id: "grp-001", name: "Sprint 42 Standups" }),
      mockContextGroupSummary({
        id: null,
        name: "Uncategorized",
        item_count: 0,
      }),
    ]);

    render(<ContextPage />);

    await waitFor(() => {
      expect(screen.getByText(/sprint 42 standups/i)).toBeInTheDocument();
    });

    expect(screen.queryByText(/uncategorized/i)).not.toBeInTheDocument();
  });

  it("shows uncategorized group when it has items", async () => {
    mockFetchGroups([
      mockContextGroupSummary({ id: "grp-001", name: "Sprint 42 Standups" }),
      mockContextGroupSummary({
        id: null,
        name: "Uncategorized",
        item_count: 2,
      }),
    ]);

    render(<ContextPage />);

    await waitFor(() => {
      expect(screen.getByText(/sprint 42 standups/i)).toBeInTheDocument();
      expect(screen.getByText(/uncategorized/i)).toBeInTheDocument();
    });
  });

  it("shows add item form when button is clicked", async () => {
    mockFetchGroups([mockContextGroupSummary()]);
    const user = userEvent.setup();

    render(<ContextPage />);

    await waitFor(() => {
      expect(screen.getByText(/sprint 42 standups/i)).toBeInTheDocument();
    });

    mockFetchGroupDetail();

    await user.click(screen.getByText(/sprint 42 standups/i));

    await waitFor(() => {
      expect(screen.getByText(/\+ add item/i)).toBeInTheDocument();
    });

    await user.click(screen.getByText(/\+ add item/i));

    expect(screen.getByPlaceholderText(/label/i)).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/content/i)).toBeInTheDocument();
  });

  it("does not show edit/delete buttons for uncategorized group", async () => {
    mockFetchGroups([
      mockContextGroupSummary({
        id: null,
        name: "Uncategorized",
        item_count: 2,
      }),
    ]);
    const user = userEvent.setup();

    render(<ContextPage />);

    await waitFor(() => {
      expect(screen.getByText(/uncategorized/i)).toBeInTheDocument();
    });

    mockFetchGroupDetail(
      mockContextGroupDetail({
        id: "uncategorized",
        name: "Uncategorized",
        items: [],
      }),
    );

    await user.click(screen.getByText(/uncategorized/i));

    await waitFor(() => {
      expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(
        /uncategorized/i,
      );
    });

    expect(screen.queryByText(/^edit$/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/^delete$/i)).not.toBeInTheDocument();
  });
});
