import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import { render } from "../test/test-utils";
import ChatHistory from "./ChatHistory";
import { mockDisplayMessage } from "../test/mocks";
import type { DisplayMessage } from "../api/types";

describe("ChatHistory", () => {
  it("renders empty state when no messages", () => {
    render(<ChatHistory messages={[]} status="idle" activeTools={[]} />);

    expect(screen.getByText(/no messages yet/i)).toBeInTheDocument();
  });

  it("renders user messages with user styling", () => {
    const messages: DisplayMessage[] = [
      mockDisplayMessage({ role: "user", content: "Hello from user" }),
    ];
    render(<ChatHistory messages={messages} status="idle" activeTools={[]} />);

    expect(screen.getByText(/hello from user/i)).toBeInTheDocument();
  });

  it("renders assistant messages with assistant styling", () => {
    const messages: DisplayMessage[] = [
      mockDisplayMessage({
        role: "assistant",
        content: "Hello from assistant",
      }),
    ];
    render(<ChatHistory messages={messages} status="idle" activeTools={[]} />);

    expect(screen.getByText(/hello from assistant/i)).toBeInTheDocument();
  });

  it("renders multiple messages in order", () => {
    const messages: DisplayMessage[] = [
      mockDisplayMessage({ role: "user", content: "First message" }),
      mockDisplayMessage({ role: "assistant", content: "Second message" }),
      mockDisplayMessage({ role: "user", content: "Third message" }),
    ];
    render(<ChatHistory messages={messages} status="idle" activeTools={[]} />);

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
    const messages: DisplayMessage[] = [
      mockDisplayMessage({
        role: "assistant",
        content:
          "Here is a detailed response with **markdown** and special chars: <>&",
      }),
    ];
    render(<ChatHistory messages={messages} status="idle" activeTools={[]} />);

    expect(
      screen.getByText(/here is a detailed response/i),
    ).toBeInTheDocument();
  });

  it("shows thinking indicator when status is thinking", () => {
    render(<ChatHistory messages={[]} status="thinking" activeTools={[]} />);

    expect(screen.getByText(/agent is thinking/i)).toBeInTheDocument();
  });

  it("shows tool activity when status is tool_calling", () => {
    render(
      <ChatHistory
        messages={[]}
        status="tool_calling"
        activeTools={[{ id: "call_1", name: "jira_search" }]}
      />,
    );

    expect(screen.getByText(/jira_search/i)).toBeInTheDocument();
  });

  it("shows streaming cursor for in-progress messages", () => {
    const messages: DisplayMessage[] = [
      mockDisplayMessage({
        role: "assistant",
        content: "Streaming text...",
        isStreaming: true,
      }),
    ];
    const { container } = render(
      <ChatHistory messages={messages} status="thinking" activeTools={[]} />,
    );

    expect(container.querySelector(".streaming-cursor")).not.toBeNull();
  });
});
