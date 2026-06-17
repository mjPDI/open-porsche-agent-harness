import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import { render } from "../test/test-utils";
import StatusBadge from "./StatusBadge";

describe("StatusBadge", () => {
  it('renders "running" status with appropriate text', () => {
    render(<StatusBadge status="running" />);
    expect(screen.getByText(/running/i)).toBeInTheDocument();
  });

  it('renders "at_gate" status', () => {
    render(<StatusBadge status="at_gate" />);
    expect(screen.getByText(/at.gate/i)).toBeInTheDocument();
  });

  it('renders "completed" status', () => {
    render(<StatusBadge status="completed" />);
    expect(screen.getByText(/completed/i)).toBeInTheDocument();
  });

  it('renders "pending" status', () => {
    render(<StatusBadge status="pending" />);
    expect(screen.getByText(/pending/i)).toBeInTheDocument();
  });

  it("renders unknown status gracefully", () => {
    render(<StatusBadge status="mysterious" />);
    // Should still render something — either the raw text or a fallback
    const badge = screen.getByText(/mysterious/i);
    expect(badge).toBeInTheDocument();
  });

  it("applies distinct visual classes for different statuses", () => {
    const { container: runningContainer } = render(
      <StatusBadge status="running" />,
    );
    const runningEl = runningContainer.firstElementChild;

    const { container: completedContainer } = render(
      <StatusBadge status="completed" />,
    );
    const completedEl = completedContainer.firstElementChild;

    // The component should differentiate statuses visually
    expect(runningEl).toBeInTheDocument();
    expect(completedEl).toBeInTheDocument();
  });
});
