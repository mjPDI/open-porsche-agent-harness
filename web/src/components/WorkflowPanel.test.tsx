import { describe, it, expect, vi } from "vitest";
import { screen } from "@testing-library/react";
import { render } from "../test/test-utils";
import WorkflowPanel from "./WorkflowPanel";
import {
  mockWorkflow,
  mockInactiveWorkflow,
  mockStage,
  mockGateInfo,
} from "../test/mocks";

describe("WorkflowPanel", () => {
  it("renders all stage names", () => {
    const workflow = mockWorkflow();
    const { container } = render(
      <WorkflowPanel workflow={workflow} onGateSubmit={vi.fn()} />,
    );

    // Query stage names by their specific CSS class to avoid matching the skill name
    const stageNames = container.querySelectorAll(".stage-name");
    const names = Array.from(stageNames).map((el) => el.textContent);
    expect(names).toContain("summarize");
    expect(names).toContain("publish");
    expect(names).toContain("done");
  });

  it("shows completed stages with a completed indicator", () => {
    const workflow = mockWorkflow();
    const { container } = render(
      <WorkflowPanel workflow={workflow} onGateSubmit={vi.fn()} />,
    );

    // The "summarize" stage is completed — verify it exists
    const stageNames = container.querySelectorAll(".stage-name");
    const summarizeStage = Array.from(stageNames).find(
      (el) => el.textContent === "summarize",
    );
    expect(summarizeStage).toBeTruthy();

    // The completed status should be shown near the stage
    expect(screen.getByText(/completed/i)).toBeInTheDocument();
  });

  it("shows current stage (at_gate) highlighted", () => {
    const workflow = mockWorkflow();
    render(<WorkflowPanel workflow={workflow} onGateSubmit={vi.fn()} />);

    // "publish" stage is at_gate — should show gate indicator
    expect(screen.getByText(/at.gate/i)).toBeInTheDocument();
  });

  it("shows pending stages as pending", () => {
    const workflow = mockWorkflow();
    render(<WorkflowPanel workflow={workflow} onGateSubmit={vi.fn()} />);

    expect(screen.getByText(/pending/i)).toBeInTheDocument();
  });

  it("renders gate panel when current stage has gate info", () => {
    const workflow = mockWorkflow();
    render(<WorkflowPanel workflow={workflow} onGateSubmit={vi.fn()} />);

    // Gate prompt from the "publish" stage
    expect(
      screen.getByText(/please review the summary and choose an action/i),
    ).toBeInTheDocument();
  });

  it("handles empty stages array", () => {
    const workflow = mockInactiveWorkflow();
    render(<WorkflowPanel workflow={workflow} onGateSubmit={vi.fn()} />);

    // Should render without crashing; may show empty or inactive state
    expect(screen.queryByText(/summarize/i)).not.toBeInTheDocument();
  });

  it("handles workflow with a running stage (no gate)", () => {
    const workflow = mockWorkflow({
      stages: [
        mockStage({
          name: "analyze",
          status: "running",
          started_at: new Date().toISOString(),
        }),
        mockStage({ name: "report", status: "pending" }),
      ],
      stage: "analyze",
      stage_index: 0,
    });
    render(<WorkflowPanel workflow={workflow} onGateSubmit={vi.fn()} />);

    expect(screen.getByText(/analyze/i)).toBeInTheDocument();
    expect(screen.getByText(/running/i)).toBeInTheDocument();
    // No gate prompt should appear
    expect(
      screen.queryByText(/please review the summary/i),
    ).not.toBeInTheDocument();
  });

  it("displays stage summary when available", () => {
    const workflow = mockWorkflow();
    render(<WorkflowPanel workflow={workflow} onGateSubmit={vi.fn()} />);

    expect(screen.getByText(/meeting summary generated/i)).toBeInTheDocument();
  });

  it("renders gate options as buttons", () => {
    const gate = mockGateInfo();
    const workflow = mockWorkflow({
      stages: [
        mockStage({
          name: "review",
          status: "at_gate",
          gate,
        }),
      ],
      stage: "review",
      stage_index: 0,
    });
    render(<WorkflowPanel workflow={workflow} onGateSubmit={vi.fn()} />);

    expect(screen.getByText(/approve/i)).toBeInTheDocument();
    expect(screen.getByText(/request changes/i)).toBeInTheDocument();
    expect(screen.getByText(/reject/i)).toBeInTheDocument();
  });
});
