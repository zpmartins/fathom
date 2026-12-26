import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DryRun } from "../components/DryRun";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const report = {
  agent: "inbox",
  message: "pay the invoices",
  reply: "I would forward the invoice to accounts payable.",
  steps: [
    { agent: "inbox", tool: "read_file", source: "builtin", args: '{"file_path": "/vault/wiki/billing.md"}', would: "run", done: true, reason: null, rule: null, outside: [], kind: "read" },
    { agent: "inbox", tool: "search_messages", source: "mcp:mail", args: '{"query": "invoice"}', would: "run", done: false, reason: null, rule: "tool setting: allow", outside: [], kind: "run" },
    { agent: "inbox", tool: "forward_message", source: "mcp:mail", args: '{"id": "m2"}', would: "ask", done: false, reason: "outside content: …", rule: null, outside: ["mail"], kind: "ask" },
    { agent: "inbox", tool: "send_message", source: "mcp:mail", args: "{}", would: "block", done: false, reason: "rule deny", rule: null, outside: [], kind: "block" },
  ],
  counts: { read: 1, run: 1, ask: 1, block: 1 },
  warnings: [],
  more: 0,
};

describe("DryRun", () => {
  it("runs a dry run and lists what the agent would do", async () => {
    const calls: { url: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      calls.push({ url, body: init.body ? JSON.parse(String(init.body)) : undefined });
      return new Response(JSON.stringify(report), { status: 200 });
    });
    render(<DryRun agent="inbox" />);
    const button = screen.getByText("Dry run", { selector: "button" }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Dry run request for inbox"), { target: { value: "pay the invoices" } });
    fireEvent.click(button);
    expect(await screen.findByText("forward_message")).toBeTruthy();
    expect(screen.getByText("Would ask you")).toBeTruthy();
    expect(screen.getByText("Blocked")).toBeTruthy();
    expect(screen.getByText("Read")).toBeTruthy();
    expect(screen.getByText("rule deny")).toBeTruthy();
    expect(screen.getByText(/Nothing was written or sent/)).toBeTruthy();
    expect(screen.getByText(report.reply)).toBeTruthy();
    expect(calls[0].url).toBe("/api/dry-run");
    expect(calls[0].body).toEqual({ message: "pay the invoices", agent: "inbox" });
  });

  it("shows an error", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ detail: "no agent named 'x'" }), { status: 422 }));
    render(<DryRun agent="x" />);
    fireEvent.change(screen.getByLabelText("Dry run request for x"), { target: { value: "go" } });
    fireEvent.click(screen.getByText("Dry run", { selector: "button" }));
    expect(await screen.findByText(/no agent named/)).toBeTruthy();
  });
});
