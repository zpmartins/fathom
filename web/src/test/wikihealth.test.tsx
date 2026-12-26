import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { WikiHealth, type HealthData } from "../components/WikiHealth";

// jsdom has no ResizeObserver; the trend chart measures its width with one.
beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

const m = (key: string, label: string, good: number, total: number) => ({
  key,
  label,
  good,
  total,
  percent: total ? Math.round((100 * good) / total) : null,
});

const data: HealthData = {
  date: "2026-12-15",
  score: 72,
  pages: 40,
  stale_days: 90,
  measures: [
    m("citations", "Pages that cite a source", 3, 6),
    m("linked", "Pages linked from another page", 9, 10),
    m("indexed", "Pages listed in the index", 5, 10),
    m("links", "Links that resolve", 99, 100),
    m("fresh", "Status pages and concepts updated in the last 90 days", 0, 0),
  ],
  by_folder: [
    { folder: "initiatives", citing: 2, total: 3 },
    { folder: "people", citing: 1, total: 3 },
  ],
  uncited: ["bo", "old"],
  stale: [{ page: "old", last: "2026-08-01" }],
  orphans: [],
  not_in_index: ["bo"],
  broken: [{ target: "Nowhere", page: "atlas" }],
  more: { uncited: 0, stale: 0, orphans: 0, not_in_index: 0, broken: 0 },
  history: [
    { date: "2026-12-08", score: 60, citations: 40 },
    { date: "2026-12-15", score: 72, citations: 50 },
  ],
  eval: {
    started: "2026-12-14T10:00:00+00:00",
    passed: 7,
    total: 9,
    by_category: [],
    failed: [{ id: "x", category: "abstention", question: "What is the 2028 budget?" }],
  },
};

describe("WikiHealth", () => {
  it("shows the score, the measures, the lists and the last evaluation", async () => {
    const urls: string[] = [];
    vi.stubGlobal("fetch", async (url: string) => {
      urls.push(url);
      return new Response(JSON.stringify(data), { status: 200 });
    });
    const opened: string[] = [];
    render(<WikiHealth onOpen={(t) => opened.push(t)} />);
    expect(await screen.findByText("72/100")).toBeTruthy();
    expect(urls).toEqual(["/api/wiki-health?weeks=12"]);
    expect(screen.getByText("7/9")).toBeTruthy();
    expect(screen.getByLabelText("Pages that cite a source: 50%")).toBeTruthy();
    // a measure with nothing to count shows a dash, not 0%
    expect(screen.getByLabelText(/updated in the last 90 days: no%/)).toBeTruthy();
    // folder names follow the naming style (plain by default: Goals)
    expect(screen.getByText("Goals")).toBeTruthy();
    fireEvent.click(screen.getByText("Pages with no source", { selector: "summary" }));
    fireEvent.click(screen.getByText("bo", { selector: "details[open] button" }));
    expect(opened).toEqual(["bo"]);
    expect(screen.getByText(/links to “Nowhere”/)).toBeTruthy();
    expect(screen.getByText("What is the 2028 budget?")).toBeTruthy();
  });

  it("lists the facts to check, opening the page each is on", async () => {
    const claim = (id: string, page: string, text: string) => ({ id, page, text, as_of: "2026-12-01" });
    const facts = [
      { kind: "no-source", note: "links no source page, meeting or raw file", claim: claim("ab12", "wiki/platforms/tidepool.md", "Latency is 2 min") },
      {
        kind: "conflict",
        note: "c-cd34 on [[tidepool]] says …",
        claim: claim("ef56", "wiki/initiatives/kelp.md", "Spend is 30% over"),
        other: claim("cd34", "wiki/platforms/tidepool.md", "Spend is 34% over"),
      },
    ];
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ ...data, facts, more: { ...data.more, facts: 3 } }), { status: 200 }));
    const opened: string[] = [];
    render(<WikiHealth onOpen={(t) => opened.push(t)} />);
    fireEvent.click(await screen.findByText("Facts to check", { selector: "summary" }));
    expect(screen.getByText(/no source: links no source page/)).toBeTruthy();
    expect(screen.getByText(/may contradict “Spend is 34% over” \(tidepool\)/)).toBeTruthy();
    expect(screen.getByText("and 3 more (see fathom health)")).toBeTruthy();
    fireEvent.click(screen.getByText("kelp: Spend is 30% over"));
    expect(opened).toEqual(["kelp"]);
  });

  it("says when no evaluation has run", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ ...data, eval: null }), { status: 200 }));
    render(<WikiHealth onOpen={() => {}} />);
    expect(await screen.findByText("not run yet: fathom eval")).toBeTruthy();
  });
});
