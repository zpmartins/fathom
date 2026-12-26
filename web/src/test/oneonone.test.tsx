import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OneOnOne, type OneOnOneView } from "../components/OneOnOne";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const VIEW: OneOnOneView = {
  stem: "ravi-menon",
  title: "Ravi Menon",
  path: "wiki/people/ravi-menon.md",
  knows_me: true,
  theirs: [{ id: "rr01", text: "Update the forecast", due: "2026-12-17", overdue: true, path: "wiki/meetings/x.md" }],
  mine: [],
  meetings: [{ stem: "2026-12-15-review", title: "Cost review", date: "2026-12-15", summary: "Went fine." }],
  questions: [],
  agenda: ["His promotion case", "Ravi owes: Update the forecast (overdue since 2026-12-17)"],
  own_points: ["His promotion case"],
  markdown: "## 1:1 with Ravi Menon\n",
};

describe("OneOnOne", () => {
  it("shows the agenda, both sides and last time", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(VIEW), { status: 200 }));
    render(<OneOnOne stem="ravi-menon" onOpenPage={() => {}} />);
    await screen.findByText("1:1 with Ravi");
    expect(screen.getByText("His promotion case").className).toBe("own");
    expect(screen.getByText("Ravi owes you")).toBeTruthy();
    expect(screen.getByText("Update the forecast")).toBeTruthy();
    expect(screen.getAllByText("Nothing open.")).toHaveLength(1);
    expect(screen.getByText("Cost review")).toBeTruthy();
  });

  it("explains the missing side without me:", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ ...VIEW, knows_me: false }), { status: 200 }));
    render(<OneOnOne stem="ravi-menon" onOpenPage={() => {}} />);
    await screen.findByText("1:1 with Ravi");
    expect(screen.getByText(/to config.yaml/)).toBeTruthy();
  });
});
