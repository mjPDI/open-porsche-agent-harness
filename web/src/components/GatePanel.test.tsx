import { describe, it, expect, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { render } from "../test/test-utils";
import GatePanel from "./GatePanel";
import { mockGateInfo, mockGateOption } from "../test/mocks";

describe("GatePanel", () => {
  it("renders gate prompt text", () => {
    const gate = mockGateInfo();
    render(<GatePanel gate={gate} onSubmit={vi.fn()} isPending={false} />);

    expect(
      screen.getByText(/please review the summary and choose an action/i),
    ).toBeInTheDocument();
  });

  it("renders all gate option buttons with labels", () => {
    const gate = mockGateInfo();
    render(<GatePanel gate={gate} onSubmit={vi.fn()} isPending={false} />);

    expect(screen.getByText(/approve/i)).toBeInTheDocument();
    expect(screen.getByText(/request changes/i)).toBeInTheDocument();
    expect(screen.getByText(/reject/i)).toBeInTheDocument();
  });

  it("shows textarea when an option has requires_input", () => {
    const gate = mockGateInfo({
      options: [
        mockGateOption({ label: "Edit", value: "edit", requires_input: true }),
      ],
    });
    render(<GatePanel gate={gate} onSubmit={vi.fn()} isPending={false} />);

    // Textarea is always visible when requires_input is true
    const textarea = document.querySelector("textarea");
    expect(textarea).toBeInTheDocument();
  });

  it("calls onSubmit with correct option value when button clicked", async () => {
    const onSubmit = vi.fn();
    const gate = mockGateInfo({
      options: [
        mockGateOption({
          label: "Approve",
          value: "approve",
          requires_input: false,
        }),
      ],
    });
    const user = userEvent.setup();
    render(<GatePanel gate={gate} onSubmit={onSubmit} isPending={false} />);

    await user.click(screen.getByText(/approve/i));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith("approve");
    });
  });

  it("calls onSubmit with option value AND message when text is provided", async () => {
    const onSubmit = vi.fn();
    const gate = mockGateInfo({
      options: [
        mockGateOption({
          label: "Request changes",
          value: "request_changes",
          requires_input: true,
        }),
      ],
    });
    const user = userEvent.setup();
    render(<GatePanel gate={gate} onSubmit={onSubmit} isPending={false} />);

    // Textarea is always visible for requires_input options
    const textarea = document.querySelector("textarea")!;
    await user.type(textarea, "Please fix the formatting");

    // Click the "Request changes" button
    await user.click(screen.getByText(/request changes/i));

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith(
        "request_changes",
        "Please fix the formatting",
      );
    });
  });

  it("disables buttons while isPending is true", () => {
    const gate = mockGateInfo();
    render(<GatePanel gate={gate} onSubmit={vi.fn()} isPending={true} />);

    const buttons = screen.getAllByRole("button");
    buttons.forEach((button) => {
      expect(button).toBeDisabled();
    });
  });

  it("handles gate with a single option", () => {
    const gate = mockGateInfo({
      options: [
        mockGateOption({
          label: "Continue",
          value: "continue",
          requires_input: false,
        }),
      ],
    });
    render(<GatePanel gate={gate} onSubmit={vi.fn()} isPending={false} />);

    expect(screen.getByText(/continue/i)).toBeInTheDocument();
    // Only one option button
    const buttons = screen.getAllByRole("button");
    expect(buttons.length).toBeGreaterThanOrEqual(1);
  });

  it("handles gate with mixed options (some requiring input, some not)", () => {
    const gate = mockGateInfo({
      options: [
        mockGateOption({
          label: "Approve",
          value: "approve",
          requires_input: false,
        }),
        mockGateOption({
          label: "Request changes",
          value: "request_changes",
          requires_input: true,
        }),
        mockGateOption({ label: "Skip", value: "skip", requires_input: false }),
      ],
    });
    render(<GatePanel gate={gate} onSubmit={vi.fn()} isPending={false} />);

    expect(screen.getByText(/approve/i)).toBeInTheDocument();
    expect(screen.getByText(/request changes/i)).toBeInTheDocument();
    expect(screen.getByText(/skip/i)).toBeInTheDocument();
  });
});
