import { afterEach, describe, expect, it, vi } from "vitest";

import { pausedSince } from "@/lib/pause";

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("pausedSince", () => {
  it("returns null when PAUSED_SINCE is unset", () => {
    vi.stubEnv("PAUSED_SINCE", undefined);
    expect(pausedSince()).toBeNull();
  });

  it("returns null when PAUSED_SINCE is empty", () => {
    vi.stubEnv("PAUSED_SINCE", "");
    expect(pausedSince()).toBeNull();
  });

  it("returns the date when PAUSED_SINCE is a real YYYY-MM-DD date", () => {
    vi.stubEnv("PAUSED_SINCE", "2026-12-05");
    expect(pausedSince()).toBe("2026-12-05");
  });

  it.each([
    "yesterday",
    "2026-12-5",
    "05-12-2026",
    "2026-12-05T10:00:00Z",
    " 2026-12-05",
    "2026-13-01",
    "2026-02-30",
  ])("returns null for a value that is not a real YYYY-MM-DD date: %j", (value) => {
    vi.stubEnv("PAUSED_SINCE", value);
    expect(pausedSince()).toBeNull();
  });
});
