import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { render } from "../test/test-utils";
import SkillActivator from "./SkillActivator";

function mockSkillsResponse(
  skills = [
    {
      name: "standup-summarizer",
      description: "Summarize standups",
      has_stages: true,
    },
    {
      name: "ticket-updater",
      description: "Update tickets",
      has_stages: false,
    },
    { name: "adr-checker", description: "Check ADRs", has_stages: true },
  ],
) {
  return new Response(JSON.stringify({ skills }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

describe("SkillActivator", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn());
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders skill dropdown when no skill is active", async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockSkillsResponse());

    render(
      <SkillActivator
        workflow={undefined}
        onActivate={vi.fn()}
        onDeactivate={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("Activate Skill")).toBeInTheDocument();
    });

    const select = screen.getByRole("combobox");
    expect(select).toBeInTheDocument();
  });

  it("populates dropdown with available skills", async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockSkillsResponse());

    render(
      <SkillActivator
        workflow={undefined}
        onActivate={vi.fn()}
        onDeactivate={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("standup-summarizer")).toBeInTheDocument();
    });
    expect(screen.getByText("ticket-updater")).toBeInTheDocument();
    expect(screen.getByText("adr-checker")).toBeInTheDocument();
  });

  it("calls onActivate with selected skill when Activate clicked", async () => {
    const onActivate = vi.fn();
    vi.mocked(fetch).mockResolvedValueOnce(mockSkillsResponse());

    const user = userEvent.setup();
    render(
      <SkillActivator
        workflow={undefined}
        onActivate={onActivate}
        onDeactivate={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByRole("combobox")).toBeInTheDocument();
    });

    // Wait for skills to load into the dropdown
    await waitFor(() => {
      expect(screen.getByText("standup-summarizer")).toBeInTheDocument();
    });

    await user.selectOptions(
      screen.getByRole("combobox"),
      "standup-summarizer",
    );
    await user.click(screen.getByText("Activate"));

    expect(onActivate).toHaveBeenCalledWith("standup-summarizer");
  });

  it("shows active skill info when workflow is active", async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockSkillsResponse());

    const workflow = {
      active: true,
      skill: "standup-summarizer",
      current_node: "summarize",
      happy_path: ["summarize", "publish"],
      started_at: new Date().toISOString(),
      traversal: [],
      edges: [],
      is_terminal: false,
      recent_runs: [],
    };

    render(
      <SkillActivator
        workflow={workflow}
        onActivate={vi.fn()}
        onDeactivate={vi.fn()}
      />,
    );

    expect(screen.getByText("Active Skill")).toBeInTheDocument();
    expect(screen.getByText("standup-summarizer")).toBeInTheDocument();
    expect(screen.getByText("Cancel Skill")).toBeInTheDocument();
  });

  it("calls onDeactivate when Cancel Skill clicked", async () => {
    const onDeactivate = vi.fn();
    vi.mocked(fetch).mockResolvedValueOnce(mockSkillsResponse());

    const user = userEvent.setup();
    const workflow = {
      active: true,
      skill: "standup-summarizer",
      current_node: "summarize",
      happy_path: ["summarize", "publish"],
      started_at: new Date().toISOString(),
      traversal: [],
      edges: [],
      is_terminal: false,
      recent_runs: [],
    };

    render(
      <SkillActivator
        workflow={workflow}
        onActivate={vi.fn()}
        onDeactivate={onDeactivate}
      />,
    );

    await user.click(screen.getByText("Cancel Skill"));
    expect(onDeactivate).toHaveBeenCalled();
  });

  it("disables Activate button when no skill selected", async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockSkillsResponse());

    render(
      <SkillActivator
        workflow={undefined}
        onActivate={vi.fn()}
        onDeactivate={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("Activate")).toBeInTheDocument();
    });

    expect(screen.getByText("Activate")).toBeDisabled();
  });

  it("disables controls when isActivating is true", async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockSkillsResponse());

    render(
      <SkillActivator
        workflow={undefined}
        onActivate={vi.fn()}
        onDeactivate={vi.fn()}
        isActivating={true}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("Activating…")).toBeInTheDocument();
    });
    expect(screen.getByText("Activating…")).toBeDisabled();
  });
});
