import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Gardener, GardenNow } from "../components/Gardener";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const set = {
  id: "g-1a2b3c4d",
  created: "2026-12-15T02:30:00+00:00",
  status: "pending",
  more: 0,
  notes: ["[[orphan]] has no page linking to it"],
  changes: [
    {
      key: "index:finops",
      kind: "index",
      path: "wiki/index.md",
      reason: "[[finops]] is not in the index: list it under Concepts",
      diff: "@@ -5 +5,2 @@\n - [[a]]\n+- [[finops]]: care",
    },
    {
      key: "schema:type:playbook",
      kind: "schema",
      path: "AGENTS.md",
      reason: "type: playbook is on 1 page but AGENTS.md does not list it",
      diff: "-type: a\n+type: a | playbook",
    },
  ],
};

function serve(current: unknown, answer: unknown = { id: set.id, status: "accepted", applied: 1, skipped: 1, commit: "abc" }) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  let cur = current;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined });
    if (method === "POST" && url.endsWith("/gardener/run")) return new Response(JSON.stringify({ current: cur }), { status: 200 });
    if (method === "POST") {
      cur = null;
      return new Response(JSON.stringify(answer), { status: 200 });
    }
    return new Response(JSON.stringify({ current: cur, declined: 0, history: [] }), { status: 200 });
  });
  return calls;
}

describe("Gardener", () => {
  it("lists the changes and accepts the ticked ones", async () => {
    const calls = serve(set);
    const changed = vi.fn();
    render(<Gardener onChanged={changed} />);
    expect(await screen.findByText("[[finops]] is not in the index: list it under Concepts")).toBeTruthy();
    expect(screen.getAllByText("AGENTS.md").length).toBe(2); // the pill and the path
    expect(screen.getByText("For a later look")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Include schema:type:playbook"));
    fireEvent.click(screen.getByText("Accept 1"));
    expect(await screen.findByText("Applied 1 change, left out 1.")).toBeTruthy();
    const post = calls.find((c) => c.method === "POST");
    expect(post?.url).toContain("/gardener/g-1a2b3c4d");
    expect(post?.body).toEqual({ decision: "accept", skip: ["schema:type:playbook"] });
    await waitFor(() => expect(changed).toHaveBeenCalled());
  });

  it("rejects, and shows nothing when nothing waits", async () => {
    const calls = serve(set, { id: set.id, status: "rejected", applied: 0, skipped: 2, commit: null });
    render(<Gardener />);
    fireEvent.click(await screen.findByText("Reject all"));
    expect(await screen.findByText(/Turned down/)).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ decision: "reject", skip: [] });
    cleanup();
    serve(null);
    const { container } = render(<Gardener />);
    await new Promise((r) => setTimeout(r, 10));
    expect(container.textContent).toBe("");
  });

  it("proposes a tidy-up on demand", async () => {
    serve(set);
    render(<GardenNow />);
    fireEvent.click(screen.getByText("Propose a tidy-up"));
    expect(await screen.findByText("2 changes proposed: see Waiting for you.")).toBeTruthy();
  });
});
