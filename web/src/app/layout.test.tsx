import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/font/google", () => ({
  Quicksand: () => ({ variable: "font-quicksand-test", className: "quicksand-test" }),
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
}));

import RootLayout, { dynamic } from "@/app/layout";

afterEach(() => {
  vi.unstubAllEnvs();
});

function render(): string {
  return renderToStaticMarkup(
    <RootLayout>
      <p>page body</p>
    </RootLayout>,
  );
}

describe("RootLayout", () => {
  it("renders every route per request so PAUSED_SINCE is never baked in at build", () => {
    expect(dynamic).toBe("force-dynamic");
  });

  it("shows the paused notice between the header and the page content", () => {
    vi.stubEnv("PAUSED_SINCE", "2026-12-05");

    const html = render();

    expect(html).toContain("Paused since");
    expect(html).toContain("5 Dec 2026");
    expect(html.indexOf("</header>")).toBeGreaterThan(-1);
    expect(html.indexOf("</header>")).toBeLessThan(html.indexOf("Paused since"));
    expect(html.indexOf("Paused since")).toBeLessThan(html.indexOf("<main"));
  });

  it("shows no notice when PAUSED_SINCE is unset", () => {
    vi.stubEnv("PAUSED_SINCE", undefined);

    const html = render();

    expect(html).toContain("page body");
    expect(html).not.toContain("Paused since");
  });
});
