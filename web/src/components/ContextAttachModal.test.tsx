import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { render } from "../test/test-utils";
import ContextAttachModal from "./ContextAttachModal";
import { mockContextItemSummary, mockSearchResult } from "../test/mocks";

// ── Helpers ──────────────────────────────────────────────────────────────────

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const defaultItems = [
  mockContextItemSummary({
    id: "ctx-1",
    label: "Standup Mon",
    kind: "transcript",
    group_id: "grp-1",
    group_name: "Sprint 42",
    content_length: 1200,
  }),
  mockContextItemSummary({
    id: "ctx-2",
    label: "VPPA-42",
    kind: "jira_ticket",
    group_id: "grp-1",
    group_name: "Sprint 42",
    content_length: 800,
  }),
  mockContextItemSummary({
    id: "ctx-3",
    label: "Random Note",
    kind: "text",
    group_id: null,
    group_name: null,
    content_length: 256,
  }),
];

function itemsResponse(items = defaultItems) {
  return jsonResponse({ items });
}

const defaultProps = {
  open: true,
  onClose: vi.fn(),
  onAttach: vi.fn(),
};

/** Set up fetch mock that always returns the items list for GET /context */
function mockFetchForBrowse(items = defaultItems) {
  vi.mocked(fetch).mockImplementation((input) => {
    const url = typeof input === "string" ? input : (input as Request).url;
    if (url.includes("/context/search")) {
      return Promise.resolve(
        jsonResponse({ results: [], total: 0 }),
      );
    }
    // GET /context (all items)
    if (url.includes("/context")) {
      return Promise.resolve(itemsResponse(items));
    }
    return Promise.resolve(jsonResponse({}, 404));
  });
}

describe("ContextAttachModal", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders nothing when open is false", () => {
    mockFetchForBrowse();
    render(
      <ContextAttachModal
        open={false}
        onClose={vi.fn()}
        onAttach={vi.fn()}
      />,
    );

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("renders modal when open is true", async () => {
    mockFetchForBrowse();
    render(<ContextAttachModal {...defaultProps} />);

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: "Attach Context" }),
      ).toBeInTheDocument();
    });
  });

  it("shows context items grouped by group name", async () => {
    mockFetchForBrowse();
    render(<ContextAttachModal {...defaultProps} />);

    // Wait for items to load
    await waitFor(() => {
      expect(screen.getByText("Standup Mon")).toBeInTheDocument();
    });

    // Group headings should appear
    expect(screen.getByText("Sprint 42")).toBeInTheDocument();
    expect(screen.getByText("Uncategorized")).toBeInTheDocument();

    // All items should be present
    expect(screen.getByText("VPPA-42")).toBeInTheDocument();
    expect(screen.getByText("Random Note")).toBeInTheDocument();
  });

  it("selecting items updates attach button count", async () => {
    mockFetchForBrowse();
    const user = userEvent.setup();
    render(<ContextAttachModal {...defaultProps} />);

    await waitFor(() => {
      expect(screen.getByText("Standup Mon")).toBeInTheDocument();
    });

    // Initially should show "Attach (0)"
    expect(screen.getByText("Attach (0)")).toBeInTheDocument();

    // Click the first item's checkbox
    const checkboxes = screen.getAllByRole("checkbox");
    await user.click(checkboxes[0]);

    expect(screen.getByText("Attach (1)")).toBeInTheDocument();

    // Click the second item
    await user.click(checkboxes[1]);

    expect(screen.getByText("Attach (2)")).toBeInTheDocument();
  });

  it("calls onAttach with selected items when attach is clicked", async () => {
    mockFetchForBrowse();
    const onAttach = vi.fn();
    const onClose = vi.fn();
    const user = userEvent.setup();
    render(
      <ContextAttachModal
        open={true}
        onClose={onClose}
        onAttach={onAttach}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("Standup Mon")).toBeInTheDocument();
    });

    // Select first item
    const checkboxes = screen.getAllByRole("checkbox");
    await user.click(checkboxes[0]);

    // Click Attach
    await user.click(screen.getByText("Attach (1)"));

    expect(onAttach).toHaveBeenCalledTimes(1);
    const attached = onAttach.mock.calls[0][0];
    expect(attached).toHaveLength(1);
    expect(attached[0].id).toBe("ctx-1");
    expect(attached[0].label).toBe("Standup Mon");

    // Should also close
    expect(onClose).toHaveBeenCalled();
  });

  it("calls onClose when cancel is clicked", async () => {
    mockFetchForBrowse();
    const onClose = vi.fn();
    const user = userEvent.setup();
    render(
      <ContextAttachModal open={true} onClose={onClose} onAttach={vi.fn()} />,
    );

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: "Attach Context" }),
      ).toBeInTheDocument();
    });

    await user.click(screen.getByText("Cancel"));

    expect(onClose).toHaveBeenCalled();
  });

  it("calls onClose when backdrop is clicked", async () => {
    mockFetchForBrowse();
    const onClose = vi.fn();
    const user = userEvent.setup();
    render(
      <ContextAttachModal open={true} onClose={onClose} onAttach={vi.fn()} />,
    );

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: "Attach Context" }),
      ).toBeInTheDocument();
    });

    // Click the backdrop (not the modal itself)
    const backdrop = screen.getByTestId("modal-backdrop");
    await user.click(backdrop);

    expect(onClose).toHaveBeenCalled();
  });

  it("search filters items", async () => {
    const searchResultData = [
      mockSearchResult({
        id: "ctx-1",
        label: "Standup Mon",
        kind: "transcript",
        snippet: "Alice: worked on VPPA-42...",
        group_name: "Sprint 42",
        content_length: 1200,
      }),
    ];

    vi.mocked(fetch).mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as Request).url;
      if (url.includes("/context/search")) {
        return Promise.resolve(
          jsonResponse({ results: searchResultData, total: 1 }),
        );
      }
      if (url.includes("/context")) {
        return Promise.resolve(itemsResponse());
      }
      return Promise.resolve(jsonResponse({}, 404));
    });

    const user = userEvent.setup();
    render(<ContextAttachModal {...defaultProps} />);

    await waitFor(() => {
      expect(
        screen.getByPlaceholderText("Search context items…"),
      ).toBeInTheDocument();
    });

    // Type a search query
    await user.type(
      screen.getByPlaceholderText("Search context items…"),
      "standup",
    );

    // Wait for debounce + search results to appear
    await waitFor(() => {
      expect(screen.getByText("Alice: worked on VPPA-42...")).toBeInTheDocument();
    });

    // The search result label should appear
    expect(screen.getByText("Standup Mon")).toBeInTheDocument();
  });

  it("shows create form when toggle is clicked", async () => {
    mockFetchForBrowse();
    const user = userEvent.setup();
    render(<ContextAttachModal {...defaultProps} />);

    await waitFor(() => {
      expect(screen.getByText("+ or paste new")).toBeInTheDocument();
    });

    await user.click(screen.getByText("+ or paste new"));

    expect(screen.getByPlaceholderText("Label")).toBeInTheDocument();
    expect(
      screen.getByPlaceholderText("Paste content here…"),
    ).toBeInTheDocument();
    expect(screen.getByText("Create & Select")).toBeInTheDocument();
  });

  it("attach button is disabled when no items selected", async () => {
    mockFetchForBrowse();
    render(<ContextAttachModal {...defaultProps} />);

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: "Attach Context" }),
      ).toBeInTheDocument();
    });

    const attachButton = screen.getByText("Attach (0)");
    expect(attachButton).toBeDisabled();
  });
});
