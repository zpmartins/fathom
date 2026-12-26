import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CodeCard, type CodeReport } from "../components/codeCard";
import { NAMES } from "../naming";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const report: CodeReport = {
  repository: "billing",
  platform: "billing",
  sha: "0123456789abcdef",
  url: null,
  page: "billing-analysis",
  repo_page: "billing-repo",
  module_pages: { "src/pay": "billing-mod-src-pay", "src/inv": "billing-mod-src-inv" },
  modules: 3,
  hotspots: [{ file: "src/pay/charge.py", module: "src/pay", commits: 3, lines: 40, score: 120, authors: 2 }],
  knowledge: [
    { module: "src/inv", commits: 2, authors: 1, bus_factor: 1, top: "Ana Silva", share: 1, risk: true },
    { module: "src/pay", commits: 3, authors: 2, bus_factor: 1, top: "Ana Silva", share: 0.67, risk: false },
  ],
  untested: ["src/pay"],
  tests: ["tests"],
  dependencies: [{ ecosystem: "Python", name: "fastapi", specs: { billing: ">=0.1", ledger: "==0.110" }, differs: true }],
  dependency_count: 3,
  history_days: 180,
  functional: {
    corpus: ["billing", "billing-design"],
    no_code: [{ key: "BIL-12", pages: ["billing-design"] }],
    undocumented: [{ operation: "GET /refunds/{id}", file: "api/openapi.yaml" }],
    documented: 2,
    trace: [{ key: "BIL-9", commits: 1, modules: ["src/inv"], first: "2026-12-10", last: "2026-12-10", pages: ["billing-design"] }],
    work_items: 2,
    keyless_commits: 1,
    commits: 3,
    keyless_modules: [],
  },
  drift: { technologies_missing: ["Kafka"], unmapped: [], cycles: [["src/inv", "src/pay"]] },
};

function serve(repos: unknown[]) {
  const urls: string[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    urls.push(url);
    return new Response(JSON.stringify({ repos }), { status: 200 });
  });
  return urls;
}

describe("CodeCard", () => {
  it("shows the analysis of the platform's repositories and opens pages", async () => {
    const urls = serve([{ repository: "billing", platform: "billing", path: "wiki/code/billing/billing-analysis.md", synced: "2026-12-15T07:45:00", report }]);
    const opened: string[] = [];
    render(<CodeCard platform="billing" n={NAMES.plain} onOpenPage={(p) => opened.push(p)} />);
    expect(await screen.findByText("BIL-12", { exact: false })).toBeTruthy();
    expect(urls[0]).toContain("/code/analysis?platform=billing");
    expect(screen.getByText("Asked for, no commit")).toBeTruthy();
    expect(screen.getByText("Kafka is listed on the project page but not found in the code.")).toBeTruthy();
    expect(screen.getByText("GET /refunds/{id}")).toBeTruthy();
    expect(screen.getByText(/fastapi has different versions/)).toBeTruthy();
    fireEvent.click(screen.getByText("Open analysis"));
    fireEvent.click(screen.getByText("Repository"));
    fireEvent.click(screen.getAllByText("src/inv")[0]);
    expect(opened).toEqual([
      "wiki/code/billing/billing-analysis.md",
      "wiki/code/billing/billing-repo.md",
      "wiki/code/billing/billing-mod-src-inv.md",
    ]);
  });

  it("uses the naming style", async () => {
    serve([{ repository: "billing", platform: "billing", path: "x", synced: null, report }]);
    render(<CodeCard platform="billing" n={NAMES.nautical} onOpenPage={() => {}} />);
    expect(await screen.findByText(`Kafka is listed on the ${NAMES.nautical.platform.toLowerCase()} page but not found in the code.`)).toBeTruthy();
  });

  it("shows nothing when no repository is bound, and a sync error per repository", async () => {
    serve([]);
    const { container } = render(<CodeCard platform="x" n={NAMES.plain} onOpenPage={() => {}} />);
    await new Promise((r) => setTimeout(r, 10));
    expect(container.textContent).toBe("");
    cleanup();
    serve([{ repository: "old", platform: "x", path: "p", synced: null, error: "old: no analysis yet; run `fathom code sync old --full`" }]);
    render(<CodeCard platform="x" n={NAMES.plain} onOpenPage={() => {}} />);
    expect(await screen.findByText(/no analysis yet/)).toBeTruthy();
  });
});
