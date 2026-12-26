import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Digest } from "../components/Digest";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

const task = (id: string, text: string, due: string | null = null) => ({ id, text, owner: "Ana", due, path: "wiki/initiatives/cloud.md" });
const data = {
  start: "2026-12-04",
  end: "2026-12-10",
  days: 7,
  commits: 3,
  by_kind: { fathom: 2, owner: 1 },
  tasks: { done: [task("t1", "Ship it")], new: [], overdue: [task("t2", "Late one", "2026-12-08")], due_soon: [], open: 2 },
  statuses: [{ path: "wiki/initiatives/cloud.md", title: "Cloud move", kind: "initiative", before: "green", after: "amber" }],
  pages: { new: [{ path: "wiki/meetings/s.md", title: "Steering", section: "meetings", changes: 1 }], updated: [], removed: [] },
  meetings: [{ path: "wiki/meetings/s.md", title: "Steering", section: "meetings", changes: 1 }],
};

function serve() {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined });
    const out = method === "POST" ? { path: "wiki/digests/2026-12-10.md", commit: "abc" } : data;
    return new Response(JSON.stringify(out), { status: 200 });
  });
  return calls;
}

describe("Digest", () => {
  it("shows the week, opens pages, goes back a week and saves", async () => {
    const calls = serve();
    const opened: string[] = [];
    render(<Digest onOpenPage={(p) => opened.push(p)} />);
    expect(await screen.findByText("Ship it")).toBeTruthy();
    expect(screen.getByText(/3 changes \(2 by Fathom, 1 owner edit\)/)).toBeTruthy();
    expect(screen.getByText("Late one")).toBeTruthy();
    expect(screen.getByText("Cloud move")).toBeTruthy();
    fireEvent.click(screen.getAllByText("Steering")[0]);
    expect(opened).toEqual(["wiki/meetings/s.md"]);
    fireEvent.click(screen.getByLabelText("Previous week"));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/digest?end=2026-12-03")).toBe(true));
    fireEvent.click(await screen.findByText("Save as a page"));
    expect(await screen.findByText("Saved: wiki/digests/2026-12-10.md")).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ end: "2026-12-10", days: 7 });
  });
});
