import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToolDecisions, type DecisionRow, type ToolOverview } from "../screens/settings/ToolDecisions";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const row = (over: Partial<DecisionRow>): DecisionRow => ({
  source: "builtin",
  tool: "search_wiki",
  decision: "allow",
  rule: "source=builtin tool=search_wiki",
  reason: "rule",
  agents: ["orchestrator", "librarian"],
  setting: null,
  permission: null,
  outside_asks: false,
  rule_index: 2,
  ...over,
});

const OVERVIEW: ToolOverview = {
  agents: ["orchestrator", "librarian", "inbox-calendar"],
  default: "ask",
  servers: { mail: { listed: true, error: null }, tracker: { listed: false, error: "not listed yet" } },
  errors: [],
  rows: [
    row({}),
    row({ tool: "write_file", decision: "deny", rule: "not permitted for librarian: add 'files'", agents: ["librarian"] }),
    row({ source: "mcp:mail", tool: "send_message", setting: "set", permission: "allow", outside_asks: true, agents: ["inbox-calendar"] }),
    row({ source: "mcp:mail", tool: "forward_message", decision: "ask", setting: "unset", rule: "tool setting: not set", agents: ["inbox-calendar"] }),
  ],
};

function serve() {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    return new Response(JSON.stringify(method === "PUT" ? { server: "mail", tools: [] } : OVERVIEW), { status: 200 });
  });
  return calls;
}

describe("ToolDecisions", () => {
  it("lists every tool by source with its decision", async () => {
    serve();
    render(<ToolDecisions />);
    await screen.findByText("Tool decisions");
    expect(screen.getByText("Built in (vault tools)")).toBeTruthy();
    expect(screen.getByText("MCP server mail")).toBeTruthy();
    expect(document.querySelector(".tool-state .pill.red")?.textContent).toBe("Blocked");
    expect(screen.getByText("asks after outside content")).toBeTruthy();
    expect(screen.getByText(/Not shown yet: tracker/)).toBeTruthy();
    expect(screen.getAllByText("set by approval rules")).toHaveLength(2);
    expect(screen.getAllByText("approval rule #2").length).toBeGreaterThan(0);
    // filters: blocked only, then one agent
    fireEvent.click(screen.getByRole("radio", { name: "Blocked" }));
    expect(screen.queryByText("send_message")).toBeNull();
    expect(screen.getByText("write_file")).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "Not set" }));
    expect(screen.getByText("forward_message")).toBeTruthy();
    expect(screen.queryByText("write_file")).toBeNull();
  });

  it("sets an MCP tool from the page", async () => {
    const calls = serve();
    render(<ToolDecisions />);
    await screen.findByText("forward_message");
    const group = screen.getByRole("radiogroup", { name: "Setting for forward_message" });
    fireEvent.click(group.querySelector("button.deny") as HTMLElement);
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.url).toContain("/settings/mcp/mail/tools");
    expect(put.body).toEqual({ permissions: { forward_message: "deny" } });
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith("/settings/tools")).length).toBe(2));
  });
});
