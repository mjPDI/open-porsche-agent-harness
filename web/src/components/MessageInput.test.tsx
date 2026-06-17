import { describe, it, expect, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { render } from "../test/test-utils";
import MessageInput from "./MessageInput";

describe("MessageInput", () => {
  it("renders input field and send button", () => {
    render(<MessageInput onSend={vi.fn()} isPending={false} />);

    const input =
      screen.getByRole("textbox") ?? document.querySelector("input, textarea");
    expect(input).toBeInTheDocument();

    // Look for a submit/send button
    const sendButton = screen
      .getAllByRole("button")
      .find(
        (btn) =>
          btn.textContent?.toLowerCase().includes("send") ||
          btn.getAttribute("aria-label")?.toLowerCase().includes("send") ||
          btn.getAttribute("type") === "submit",
      );
    expect(sendButton).toBeDefined();
  });

  it("send button is disabled when input is empty", () => {
    render(<MessageInput onSend={vi.fn()} isPending={false} />);

    const buttons = screen.getAllByRole("button");
    const sendButton = buttons.find(
      (btn) =>
        btn.textContent?.toLowerCase().includes("send") ||
        btn.getAttribute("aria-label")?.toLowerCase().includes("send") ||
        btn.getAttribute("type") === "submit",
    );

    // Button should be disabled or the form should not submit with empty input
    if (sendButton) {
      expect(sendButton).toBeDisabled();
    }
  });

  it("typing in input enables send button", async () => {
    const user = userEvent.setup();
    render(<MessageInput onSend={vi.fn()} isPending={false} />);

    const input = screen.getByRole("textbox");
    await user.type(input, "Hello");

    await waitFor(() => {
      const buttons = screen.getAllByRole("button");
      const sendButton = buttons.find(
        (btn) =>
          btn.textContent?.toLowerCase().includes("send") ||
          btn.getAttribute("aria-label")?.toLowerCase().includes("send") ||
          btn.getAttribute("type") === "submit",
      );
      if (sendButton) {
        expect(sendButton).not.toBeDisabled();
      }
    });
  });

  it("clicking send calls onSend with message text", async () => {
    const onSend = vi.fn();
    const user = userEvent.setup();
    render(<MessageInput onSend={onSend} isPending={false} />);

    const input = screen.getByRole("textbox");
    await user.type(input, "Test message");

    const buttons = screen.getAllByRole("button");
    const sendButton = buttons.find(
      (btn) =>
        btn.textContent?.toLowerCase().includes("send") ||
        btn.getAttribute("aria-label")?.toLowerCase().includes("send") ||
        btn.getAttribute("type") === "submit",
    )!;
    await user.click(sendButton);

    await waitFor(() => {
      expect(onSend).toHaveBeenCalledWith("Test message", undefined);
    });
  });

  it("pressing Enter submits the message", async () => {
    const onSend = vi.fn();
    const user = userEvent.setup();
    render(<MessageInput onSend={onSend} isPending={false} />);

    const input = screen.getByRole("textbox");
    await user.type(input, "Enter message{Enter}");

    await waitFor(() => {
      expect(onSend).toHaveBeenCalledWith("Enter message", undefined);
    });
  });

  it("clears input after sending", async () => {
    const onSend = vi.fn();
    const user = userEvent.setup();
    render(<MessageInput onSend={onSend} isPending={false} />);

    const input = screen.getByRole("textbox") as
      | HTMLInputElement
      | HTMLTextAreaElement;
    await user.type(input, "Will be cleared");

    const buttons = screen.getAllByRole("button");
    const sendButton = buttons.find(
      (btn) =>
        btn.textContent?.toLowerCase().includes("send") ||
        btn.getAttribute("aria-label")?.toLowerCase().includes("send") ||
        btn.getAttribute("type") === "submit",
    )!;
    await user.click(sendButton);

    await waitFor(() => {
      expect(input).toHaveValue("");
    });
  });

  it("disables input while isPending is true", () => {
    render(<MessageInput onSend={vi.fn()} isPending={true} />);

    const input = screen.getByRole("textbox");
    expect(input).toBeDisabled();

    const buttons = screen.getAllByRole("button");
    buttons.forEach((button) => {
      expect(button).toBeDisabled();
    });
  });

  it("renders an attach context button", () => {
    render(<MessageInput onSend={vi.fn()} isPending={false} />);

    const attachButton = screen.getByRole("button", {
      name: /attach context/i,
    });
    expect(attachButton).toBeInTheDocument();
    expect(attachButton).not.toBeDisabled();
  });

  it("disables attach button while isPending is true", () => {
    render(<MessageInput onSend={vi.fn()} isPending={true} />);

    const attachButton = screen.getByRole("button", {
      name: /attach context/i,
    });
    expect(attachButton).toBeDisabled();
  });
});
