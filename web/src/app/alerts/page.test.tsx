// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AlertStreamState } from "@/hooks/useAlertStream";
import type { PaginatedAlerts } from "@/types/api";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn() }),
  usePathname: () => "/alerts",
  useSearchParams: () => new URLSearchParams(),
}));

const { mockUseAlertStream } = vi.hoisted(() => ({ mockUseAlertStream: vi.fn() }));

vi.mock("@/hooks/useAlertStream", () => ({
  useAlertStream: mockUseAlertStream,
}));

vi.mock("@/lib/api/server", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api/server")>("@/lib/api/server");
  return { ...actual, getJson: vi.fn() };
});

import AlertsPage from "@/app/alerts/page";
import { getJson } from "@/lib/api/server";

const mockGetJson = vi.mocked(getJson);

beforeEach(() => {
  const empty: PaginatedAlerts = { items: [], page: 1, page_size: 25, total: 0 };
  mockGetJson.mockResolvedValue(empty);
  mockUseAlertStream.mockReturnValue({ status: "live", updates: 0 } satisfies AlertStreamState);
});

afterEach(() => {
  vi.unstubAllEnvs();
  mockGetJson.mockReset();
  mockUseAlertStream.mockReset();
});

describe("AlertsPage pause wiring", () => {
  it("opens no stream and shows no live indicator while paused", async () => {
    vi.stubEnv("PAUSED_SINCE", "2026-12-05");

    render(await AlertsPage({ searchParams: Promise.resolve({}) }));

    expect(screen.getByRole("heading", { name: "Alert queue" })).toBeTruthy();
    expect(mockUseAlertStream).not.toHaveBeenCalled();
    expect(screen.queryByText("Live")).toBeNull();
  });

  it("keeps the live indicator when not paused", async () => {
    vi.stubEnv("PAUSED_SINCE", undefined);

    render(await AlertsPage({ searchParams: Promise.resolve({}) }));

    expect(mockUseAlertStream).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Live")).toBeTruthy();
  });
});
