// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PausedNotice } from "@/components/ui/PausedNotice";

describe("PausedNotice", () => {
  it("shows the paused copy with the formatted day", () => {
    render(<PausedNotice since="2026-12-05" />);

    const text = (screen.getByRole("status").textContent ?? "").replace(/\s+/g, " ").trim();
    expect(text).toBe(
      "Paused since 5 Dec 2026 — the honeypot is off, so no new alerts are arriving. Everything shown was collected before then.",
    );
  });

  it("marks the day up as a machine-readable time", () => {
    render(<PausedNotice since="2026-12-05" />);

    const times = screen.getByRole("status").querySelectorAll("time");
    expect(times).toHaveLength(1);
    expect(times[0]?.getAttribute("datetime")).toBe("2026-12-05");
    expect(times[0]?.textContent).toBe("5 Dec 2026");
  });

  it("renders nothing when not paused", () => {
    const { container } = render(<PausedNotice since={null} />);

    expect(container.firstChild).toBeNull();
  });
});
