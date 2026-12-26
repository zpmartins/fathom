import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { McpCalls } from "../components/McpCalls";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const call = {
  id: "m-1a2b3c4d",
  tool: "add_decision",
  client: "claude-code",
  created: "2026-12-15T22:10:00+00:00",
  status: "pending",
  what: "File a decision on billing: Retry failed charges twice",
  reason: "rule ask",
  result: null,
};

function serve(pending: unknown[], answer: unknown = { ...call, status: "approved", result: "Filed on [[billing]]" }) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  let left = [...pending];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined });
    if (method === "POST") {
      left = [];
      return new Response(JSON.stringify(answer), { status: 200 });
    }
    return new Response(JSON.stringify({ pending: left }), { status: 200 });
  });
  return calls;
}

describe("McpCalls", () => {
  it("lists waiting calls and approves one", async () => {
    const calls = serve([call, { ...call, id: "m-2", tool: "add_source", what: "Save a source (docs): Design", preview: "# Design\nBody" }]);
    const changed = vi.fn();
    render(<McpCalls onChanged={changed} />);
    expect(await screen.findByText("File a decision on billing: Retry failed charges twice")).toBeTruthy();
    expect(screen.getAllByText("claude-code").length).toBe(2);
    expect(screen.getByText("Show the text")).toBeTruthy();
    fireEvent.click(screen.getAllByText("Approve")[0]);
    expect(await screen.findByText("Approved: Filed on [[billing]]")).toBeTruthy();
    const post = calls.find((c) => c.method === "POST");
    expect(post?.url).toContain("/mcp/pending/m-1a2b3c4d");
    expect(post?.body).toEqual({ decision: "approve" });
    await waitFor(() => expect(changed).toHaveBeenCalled());
  });

  it("shows a failed call as an error, and nothing when nothing waits", async () => {
    serve([call], { ...call, status: "failed", result: "Error: not done: no page 'billing'" });
    render(<McpCalls />);
    fireEvent.click(await screen.findByText("Reject"));
    expect(await screen.findByText("Error: not done: no page 'billing'")).toBeTruthy();
    cleanup();
    serve([]);
    const { container } = render(<McpCalls />);
    await new Promise((r) => setTimeout(r, 10));
    expect(container.textContent).toBe("");
  });
});
