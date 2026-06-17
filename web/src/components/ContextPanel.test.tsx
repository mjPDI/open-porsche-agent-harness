import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { render } from "../test/test-utils";
import ContextPanel from "./ContextPanel";
import { mockThreadContextItem, mockContextItemSummary } from "../test/mocks";

// Helper to build mock fetch responses
function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function threadContextResponse(items = [mockThreadContextItem()]) {
  return jsonResponse({ thread_id: "t1", items });
}

function catalogResponse(
  items = [
    mockContextItemSummary({ id: "cat-1", label: "Catalog Item 1" }),
    mockContextItemSummary({
      id: "cat-2",
      kind: "jira_ticket",
      label: "VPPA-42",
      content_length: 1400,
    }),
  ],
) {
  return jsonResponse({ items });
}

describe("ContextPanel", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows empty state when no context is attached", async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse([]))
      .mockResolvedValueOnce(catalogResponse([]));

    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText(/no context attached/i)).toBeInTheDocument();
    });
  });

  it("renders attached context items with labels", async () => {
    const items = [
      mockThreadContextItem({
        id: "ctx-1",
        label: "Standup 2026-06-11",
        kind: "transcript",
        content: "Alice: worked on things",
      }),
      mockThreadContextItem({
        id: "ctx-2",
        label: "VPPA-42",
        kind: "jira_ticket",
        content: "As a user I want...",
      }),
    ];
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse(items))
      .mockResolvedValueOnce(catalogResponse([]));

    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText("Standup 2026-06-11")).toBeInTheDocument();
    });
    expect(screen.getByText("VPPA-42")).toBeInTheDocument();
  });

  it("shows item count in title when items are attached", async () => {
    const items = [
      mockThreadContextItem({ id: "ctx-1" }),
      mockThreadContextItem({ id: "ctx-2" }),
    ];
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse(items))
      .mockResolvedValueOnce(catalogResponse([]));

    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText("Context (2 items)")).toBeInTheDocument();
    });
  });

  it("shows singular item count for one item", async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse([mockThreadContextItem()]))
      .mockResolvedValueOnce(catalogResponse([]));

    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText("Context (1 item)")).toBeInTheDocument();
    });
  });

  it("shows remove button for each attached item", async () => {
    const items = [
      mockThreadContextItem({ id: "ctx-1", label: "Item A" }),
      mockThreadContextItem({ id: "ctx-2", label: "Item B" }),
    ];
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse(items))
      .mockResolvedValueOnce(catalogResponse([]));

    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText("Item A")).toBeInTheDocument();
    });

    const removeButtons = screen.getAllByTitle("Remove from thread");
    expect(removeButtons).toHaveLength(2);
  });

  it("calls setContext without the item when remove is clicked", async () => {
    const items = [
      mockThreadContextItem({ id: "ctx-1", label: "Item A" }),
      mockThreadContextItem({ id: "ctx-2", label: "Item B" }),
    ];
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse(items))
      .mockResolvedValueOnce(catalogResponse([]))
      // The PUT call when remove is clicked
      .mockResolvedValueOnce(
        jsonResponse({ thread_id: "t1", context_ids: ["ctx-2"] }),
      );

    const user = userEvent.setup();
    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText("Item A")).toBeInTheDocument();
    });

    const removeButton = screen.getByLabelText("Remove Item A");
    await user.click(removeButton);

    // Verify the PUT was called
    await waitFor(() => {
      const calls = vi.mocked(fetch).mock.calls;
      const putCall = calls.find(
        (c) => typeof c[1] === "object" && c[1]?.method === "PUT",
      );
      expect(putCall).toBeDefined();
      const body = JSON.parse(putCall![1]!.body as string);
      expect(body.context_ids).toEqual(["ctx-2"]);
    });
  });

  it('shows paste form when "Paste text" is clicked', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse([]))
      .mockResolvedValueOnce(catalogResponse([]));

    const user = userEvent.setup();
    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText("+ Paste text")).toBeInTheDocument();
    });

    await user.click(screen.getByText("+ Paste text"));

    expect(screen.getByPlaceholderText(/label/i)).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/paste content/i)).toBeInTheDocument();
  });

  it('shows catalog picker when "From catalog" is clicked', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse([]))
      .mockResolvedValueOnce(catalogResponse());

    const user = userEvent.setup();
    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText("From catalog")).toBeInTheDocument();
    });

    await user.click(screen.getByText("From catalog"));

    await waitFor(() => {
      expect(screen.getByText(/Catalog Item 1/)).toBeInTheDocument();
    });
    expect(screen.getByText(/VPPA-42/)).toBeInTheDocument();
  });

  it("shows empty catalog message when no items are available", async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse([]))
      .mockResolvedValueOnce(catalogResponse([]));

    const user = userEvent.setup();
    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText("From catalog")).toBeInTheDocument();
    });

    await user.click(screen.getByText("From catalog"));

    await waitFor(() => {
      expect(screen.getByText(/no items available/i)).toBeInTheDocument();
    });
  });

  it("filters already-attached items from catalog", async () => {
    const attached = [
      mockThreadContextItem({ id: "cat-1", label: "Already Attached" }),
    ];
    const catalog = [
      mockContextItemSummary({ id: "cat-1", label: "Already Attached" }),
      mockContextItemSummary({ id: "cat-2", label: "Available Item" }),
    ];
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse(attached))
      .mockResolvedValueOnce(catalogResponse(catalog));

    const user = userEvent.setup();
    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText("From catalog")).toBeInTheDocument();
    });

    await user.click(screen.getByText("From catalog"));

    await waitFor(() => {
      expect(screen.getByText(/Available Item/)).toBeInTheDocument();
    });
    // The already-attached label should appear in the attached list,
    // but not in the catalog picker
    const catalogCheckboxes = screen.getAllByRole("checkbox");
    expect(catalogCheckboxes).toHaveLength(1);
  });

  it("hides paste form on cancel", async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse([]))
      .mockResolvedValueOnce(catalogResponse([]));

    const user = userEvent.setup();
    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText("+ Paste text")).toBeInTheDocument();
    });

    await user.click(screen.getByText("+ Paste text"));
    expect(screen.getByPlaceholderText(/label/i)).toBeInTheDocument();

    await user.click(screen.getByText("Cancel"));
    expect(screen.queryByPlaceholderText(/label/i)).not.toBeInTheDocument();
    expect(screen.getByText("+ Paste text")).toBeInTheDocument();
  });

  it("shows kind metadata for attached items", async () => {
    const items = [
      mockThreadContextItem({
        id: "ctx-1",
        kind: "transcript",
        content: "x".repeat(2048),
      }),
    ];
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse(items))
      .mockResolvedValueOnce(catalogResponse([]));

    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText(/transcript/)).toBeInTheDocument();
    });
    // Should show size
    expect(screen.getByText(/2\.0 KB/)).toBeInTheDocument();
  });

  it("disables add button when label or content is empty", async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse([]))
      .mockResolvedValueOnce(catalogResponse([]));

    const user = userEvent.setup();
    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText("+ Paste text")).toBeInTheDocument();
    });

    await user.click(screen.getByText("+ Paste text"));

    const addButton = screen.getByText("Add");
    expect(addButton).toBeDisabled();

    // Type only label
    await user.type(screen.getByPlaceholderText(/label/i), "Test");
    expect(addButton).toBeDisabled();
  });

  it("enables add button when both label and content are filled", async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(threadContextResponse([]))
      .mockResolvedValueOnce(catalogResponse([]));

    const user = userEvent.setup();
    render(<ContextPanel threadId="t1" />);

    await waitFor(() => {
      expect(screen.getByText("+ Paste text")).toBeInTheDocument();
    });

    await user.click(screen.getByText("+ Paste text"));

    await user.type(screen.getByPlaceholderText(/label/i), "My Item");
    await user.type(
      screen.getByPlaceholderText(/paste content/i),
      "Some content here",
    );

    const addButton = screen.getByText("Add");
    expect(addButton).not.toBeDisabled();
  });
});
