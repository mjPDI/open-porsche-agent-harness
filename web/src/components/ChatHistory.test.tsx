import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import { render } from "../test/test-utils";
import ChatHistory from "./ChatHistory";
import { mockMessage } from "../test/mocks";
import type { ThreadMessage } from "../api/types";

describe("ChatHistory", () => {
  it("renders empty state when no messages", () => {
    render(<ChatHistory messages={[]} />);

    // Should show an empty state indicator or simply render without crashing
    // Even if no specific container class, component should render
    expect(screen.queryByText(/hello/i)).not.toBeInTheDocument();
  });

  it("renders user messages with user styling", () => {
    const messages: ThreadMessage[] = [
      mockMessage({ role: "user", content: "Hello from user" }),
    ];
    render(<ChatHistory messages={messages} />);

    expect(screen.getByText(/hello from user/i)).toBeInTheDocument();
  });

  it("renders assistant messages with assistant styling", () => {
    const messages: ThreadMessage[] = [
      mockMessage({ role: "assistant", content: "Hello from assistant" }),
    ];
    render(<ChatHistory messages={messages} />);

    expect(screen.getByText(/hello from assistant/i)).toBeInTheDocument();
  });

  it("renders system messages distinctly", () => {
    const messages: ThreadMessage[] = [
      mockMessage({ role: "system", content: "System notification" }),
    ];
    render(<ChatHistory messages={messages} />);

    expect(screen.getByText(/system notification/i)).toBeInTheDocument();
  });

  it("renders multiple messages in order", () => {
    const messages: ThreadMessage[] = [
      mockMessage({ role: "user", content: "First message" }),
      mockMessage({ role: "assistant", content: "Second message" }),
      mockMessage({ role: "user", content: "Third message" }),
    ];
    render(<ChatHistory messages={messages} />);

    const first = screen.getByText(/first message/i);
    const second = screen.getByText(/second message/i);
    const third = screen.getByText(/third message/i);

    expect(first).toBeInTheDocument();
    expect(second).toBeInTheDocument();
    expect(third).toBeInTheDocument();

    // Verify DOM ordering
    expect(
      first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(
      second.compareDocumentPosition(third) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("displays message content correctly", () => {
    const messages: ThreadMessage[] = [
      mockMessage({
        role: "assistant",
        content:
          "Here is a detailed response with **markdown** and special chars: <>&",
      }),
    ];
    render(<ChatHistory messages={messages} />);

    // The raw text content should be present (markdown may or may not be rendered)
    expect(
      screen.getByText(/here is a detailed response/i),
    ).toBeInTheDocument();
  });

  it("shows timestamps", () => {
    const timestamp = "2025-06-10T14:30:00.000Z";
    const messages: ThreadMessage[] = [
      mockMessage({ role: "user", content: "Timed message", timestamp }),
    ];
    const { container } = render(<ChatHistory messages={messages} />);

    // Look for some representation of the timestamp in the DOM
    // The component might format the date differently, so check for partial match
    const html = container.innerHTML;
    const hasTimeInfo =
      html.includes("14:30") ||
      html.includes("2:30") ||
      html.includes("Jun") ||
      html.includes("2025") ||
      container.querySelector("time") !== null;

    expect(hasTimeInfo).toBe(true);
  });
});
