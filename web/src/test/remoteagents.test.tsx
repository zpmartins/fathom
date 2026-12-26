import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RemoteAgents } from "../screens/settings/RemoteAgents";
import { RunPanel, type Run } from "../screens/settings/Workflows";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

type Call = { url: string; method: string; body: any };
function stub(answer: (c: Call) => unknown) {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const c = { url, method: init.method ?? "GET", body: init.body ? JSON.parse(String(init.body)) : undefined };
    calls.push(c);
    return new Response(JSON.stringify(answer(c) ?? {}), { status: 200 });
  });
  return calls;
}

const partner = {
  name: "partner",
  url: "https://agent.example.com",
  description: "Market facts",
  token: "PARTNER_TOKEN",
  token_set: false,
  permission: null,
  card_name: "Partner research agent",
  card_description: "",
  skills: ["Market research"],
  endpoint: "https://agent.example.com/a2a/v1",
  version: "1.0",
  checked: "2026-12-22T17:00:00",
};

describe("RemoteAgents", () => {
  it("lists agents, sets Run and adds one", async () => {
    const calls = stub((c) => (c.method === "GET" ? { agents: [partner], error: null, dummy: false } : partner));
    render(<RemoteAgents />);
    expect(await screen.findByText("Partner research agent")).toBeTruthy();
    expect(screen.getByText("not set: asks")).toBeTruthy();
    expect(screen.getByText("PARTNER_TOKEN not set")).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "Run" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")).toMatchObject({ url: "/api/settings/remote-agents/partner/permission", body: { permission: "run" } });
    fireEvent.click(screen.getByText("Add remote agent"));
    fireEvent.change(screen.getByPlaceholderText("partner-research"), { target: { value: "other" } });
    fireEvent.click(screen.getByText("Add"));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/settings/remote-agents/other")).toBe(true));
    expect(calls.find((c) => c.url === "/api/settings/remote-agents/other")!.body).toMatchObject({ url: "https://", new: true, token: null });
  });
});

describe("a remote step that waits", () => {
  it("shows the message and sends it on request", async () => {
    const run: Run = {
      run_id: "workflow-r-1",
      workflow: "r",
      status: "waiting",
      started: "2026-12-22T10:00:00",
      input: "",
      results: [],
      waiting: { kind: "remote", step: "research", agent: "partner", text: "Send this to the remote agent partner?", last: "Market size of Kelp?" },
      error: null,
      dry: false,
      diagram: "",
    };
    const calls = stub(() => ({ ...run, status: "done", waiting: null }));
    const changed = vi.fn();
    render(<RunPanel run={run} onChange={changed} onClose={() => {}} />);
    expect(screen.getByText("Market size of Kelp?")).toBeTruthy();
    fireEvent.click(screen.getByText("Send"));
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(calls[0].body).toEqual({ decision: "continue" });
  });
});
