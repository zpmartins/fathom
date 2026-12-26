import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Approvals, threadLabel } from "../screens/Approvals";
import type { Interrupt } from "../api";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

const approval = (thread: string, tool: string): Interrupt => ({
  thread_id: thread,
  id: `i-${thread}`,
  kind: "approval",
  payload: { tool, args: {}, always: true },
});
const pending: Interrupt[] = [
  approval("routine-inbox-2026-12-10", "label_message"),
  approval("abc12345-0000-0000-0000-000000000000", "delete"),
  { thread_id: "q1", id: "iq", kind: "question", payload: { questions: ["Who?"] } },
];

function serve(hints: unknown[] = []) {
  const calls: { url: string; method: string; body: any }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined });
    const out = url === "/api/approval-hints" && method === "GET" ? { hints } : { thread_id: "x", reply: "ok", interrupt: null, commit: null, warnings: [] };
    return new Response(JSON.stringify(out), { status: 200 });
  });
  return calls;
}

describe("Approvals", () => {
  it("names threads in words", () => {
    expect(threadLabel("routine-daily-brief-2026-12-10")).toBe("Routine daily-brief · 2026-12-10");
    expect(threadLabel("agenda-2026-12-10")).toBe("Reading the calendar · 2026-12-10");
    expect(threadLabel("mcp-claude-code-0123456789ab")).toBe("Asked by claude-code over MCP · 012345");
    expect(threadLabel("draft-send-d-1a2b3c4d-9f8e7d")).toBe("Sending a reply · d-1a2b3c4d");
    expect(threadLabel("meeting-2026-12-10-atlas-sync.capture")).toBe("Meeting notes · atlas sync · 2026-12-10");
    expect(threadLabel("inbox-2026-12-10-list")).toBe("Inbox · new mail · 2026-12-10");
    expect(threadLabel("inbox-2026-12-10-1a2b3c")).toBe("Inbox · an email · 2026-12-10");
  });

  it("approves the selected approvals one after another", async () => {
    const calls = serve();
    let changed = 0;
    render(<Approvals pending={pending} onChanged={() => changed++} onOpenThread={() => {}} />);
    fireEvent.click(screen.getByLabelText("All approvals"));
    fireEvent.click(screen.getByText("Approve selected (2)"));
    await waitFor(() => expect(screen.getByText("Approved 2.")).toBeTruthy());
    const answers = calls.filter((c) => c.method === "POST");
    expect(answers.map((c) => c.url)).toEqual([
      "/api/approvals/routine-inbox-2026-12-10",
      "/api/approvals/abc12345-0000-0000-0000-000000000000",
    ]);
    expect(answers[0].body).toEqual({ interrupt_id: "i-routine-inbox-2026-12-10", value: { type: "approve" } });
    expect(changed).toBe(1);
  });

  it("answers with the keyboard", async () => {
    const calls = serve();
    const opened: string[] = [];
    render(<Approvals pending={pending} onChanged={() => {}} onOpenThread={(id) => opened.push(id)} />);
    fireEvent.keyDown(window, { key: "j" });
    fireEvent.keyDown(window, { key: "r" });
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.url).toBe("/api/approvals/abc12345-0000-0000-0000-000000000000");
    expect(post.body.value).toEqual({ type: "reject" });
    await screen.findByText("Rejected 1.");
    fireEvent.keyDown(window, { key: "j" });
    fireEvent.keyDown(window, { key: "a" }); // a question: nothing happens
    fireEvent.keyDown(window, { key: "o" });
    expect(opened).toEqual(["q1"]);
    expect(calls.filter((c) => c.method === "POST").length).toBe(1);
  });

  it("offers an always-allow rule and saves it", async () => {
    const calls = serve([{ key: "mcp:mail|label_message", tool: "label_message", source: "mcp:mail", approvals: 5, last: "", agents: [] }]);
    render(<Approvals pending={[]} onChanged={() => {}} onOpenThread={() => {}} />);
    expect(await screen.findByText(/5 times in the last/)).toBeTruthy();
    fireEvent.click(screen.getByText("Always allow"));
    await waitFor(() => expect(screen.getByText(/now runs without asking/)).toBeTruthy());
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ key: "mcp:mail|label_message", action: "accept" });
  });
});
