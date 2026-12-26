import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { IssueOffers } from "../components/IssueOffers";
import { IssueTodosCard } from "../screens/settings/IssueTodos";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function stub(routes: Record<string, unknown>) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined });
    const key = Object.keys(routes).find((k) => url.includes(k) && (k.startsWith(method + " ") ? true : !k.includes(" ")))
      ?? Object.keys(routes).find((k) => k.startsWith(method + " ") && url.includes(k.slice(method.length + 1)));
    return new Response(JSON.stringify(key ? routes[key] : {}), { status: 200 });
  });
  return calls;
}

const offer = { id: "j-1a2b", action: "aaa3", key: "ABC-3", text: "Write the runbook", status: "In Review", created: "2026-12-19T07:00:00+00:00" };

describe("IssueOffers", () => {
  it("moves an issue to done on request", async () => {
    let left = [offer];
    const calls: { url: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      if ((init.method ?? "GET") === "POST") {
        calls.push({ url, body: JSON.parse(String(init.body)) });
        left = [];
        return new Response(JSON.stringify({ result: "ABC-3 moved to Done" }), { status: 200 });
      }
      return new Response(JSON.stringify({ offers: left }), { status: 200 });
    });
    const changed = vi.fn();
    render(<IssueOffers onChanged={changed} />);
    expect(await screen.findByText("🎫 ABC-3")).toBeTruthy();
    expect(screen.getByText("You ticked: Write the runbook")).toBeTruthy();
    fireEvent.click(screen.getByText("Move to done"));
    expect(await screen.findByText("ABC-3 moved to Done")).toBeTruthy();
    expect(calls[0]).toEqual({ url: "/api/issue-todos/offers/j-1a2b", body: { decision: "move" } });
    await waitFor(() => expect(changed).toHaveBeenCalled());
  });

  it("shows nothing when nothing waits", async () => {
    stub({ "/issue-todos/offers": { offers: [] } });
    const { container } = render(<IssueOffers />);
    await waitFor(() => expect(container.innerHTML).toBe(""));
  });
});

describe("IssueTodosCard", () => {
  it("shows the linked to-dos and turns the check on", async () => {
    const calls = stub({
      "/settings/issue-todos": { dummy: true, enabled: false, schedule: "*/30 * * * *", source: "dummy tracker (dummy tracker)", linked: 3, waiting: 1, next_run: null, last_check: null, results: ["ABC-1 is Done: ticked 'Ship the export'"] },
    });
    render(<IssueTodosCard />);
    expect(await screen.findByText(/3 linked to-dos, 1 waiting for you/)).toBeTruthy();
    expect(screen.getByText("ABC-1 is Done: ticked 'Ship the export'")).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox"));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT" && JSON.stringify(c.body) === JSON.stringify({ enabled: true }))).toBe(true));
  });
});
