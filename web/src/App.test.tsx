import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render } from "./test/test-utils";
import App from "./App";

describe("App", () => {
  beforeEach(() => {
    // Mock fetch to prevent real API calls from pages that fetch on mount
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({}), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders without crashing", () => {
    const { container } = render(<App />);
    expect(container).toBeTruthy();
    expect(container.innerHTML.length).toBeGreaterThan(0);
  });

  it("shows content on the page", () => {
    const { container } = render(<App />);

    // The App should render meaningful content
    expect(container.children.length).toBeGreaterThan(0);
  });

  it("renders links or navigation elements", () => {
    const { container } = render(<App />);

    // Look for any anchors — the current scaffold App has documentation links
    const links = container.querySelectorAll("a");
    expect(links.length).toBeGreaterThan(0);
  });

  it("renders interactive elements", () => {
    const { container } = render(<App />);

    // The App should contain buttons or interactive elements
    const interactiveEls = container.querySelectorAll(
      'button, a, [role="button"]',
    );
    expect(interactiveEls.length).toBeGreaterThan(0);
  });
});
