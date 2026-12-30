import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Interrupt } from "../api";
import { AnswerForm, InterruptSummary } from "../components/AnswerForm";
import { AgentLimitForm, type AgentUsage, runningCost } from "../screens/settings/Limits";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function stub() {
  const calls: { url: string; method: string; body: any }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    calls.push({ url, method: init.method ?? "GET", body: init.body ? JSON.parse(String(init.body)) : undefined });
    return new Response(JSON.stringify({ reply: "ok", interrupt: null, warnings: [] }), { status: 200 });
  });
  return calls;
}

const agent: AgentUsage = {
  agent: "librarian",
  calls: 3,
  input: 900,
  output: 100,
  cache_read: 0,
  cost: 1.5,
  unpriced_calls: 0,
  largest_request: 600,
  by_model: [],
  monthly_tokens: 5000,
  request_tokens: null,
  share: 0.2,
  level: "ok",
};

const limit = (payload: object): Interrupt => ({
  thread_id: "t1",
  id: "i1",
  kind: "limit",
  payload: {
    agent: "librarian",
    model: "fast (openai:small), $0.5 in and $2 out per million tokens",
    limits: ["This month, agent librarian: 5,000 tokens used of 5,000 tokens"],
    more: "500 tokens",
    handover: null,
    ...payload,
  },
});

describe("a reached limit", () => {
  it("names the main agent's model before handing over", async () => {
    const calls = stub();
    const intr = limit({ handover: "main (anthropic:big), $5 in and $25 out per million tokens" });
    render(
      <>
        <InterruptSummary intr={intr} />
        <AnswerForm intr={intr} onDone={() => {}} />
      </>,
    );
    expect(screen.getByText(/5,000 tokens used of 5,000/)).toBeTruthy();
    expect(screen.getByText(/finish on main \(anthropic:big\), \$5 in/)).toBeTruthy();
    fireEvent.click(screen.getByText("Let the main agent finish"));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].body).toEqual({ interrupt_id: "i1", value: { type: "handover" } });
  });

  it("offers no handover when there is none", async () => {
    const calls = stub();
    render(<AnswerForm intr={limit({})} onDone={() => {}} />);
    expect(screen.queryByText("Let the main agent finish")).toBeNull();
    fireEvent.click(screen.getByText("Go on: 500 tokens more"));
    await waitFor(() => expect(calls[0].body.value).toEqual({ type: "go_on" }));
  });
});

describe("limits of an agent", () => {
  it("saves both limits, an empty box meaning none", async () => {
    const calls = stub();
    const saved = vi.fn();
    render(<AgentLimitForm a={agent} onSaved={saved} />);
    const button = screen.getByText("Save limits") as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Tokens per request"), { target: { value: "1.5" } });
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Tokens per request"), { target: { value: "2000" } });
    fireEvent.change(screen.getByLabelText("Tokens a month"), { target: { value: "" } });
    fireEvent.click(button);
    await waitFor(() => expect(saved).toHaveBeenCalled());
    expect(calls[0]).toMatchObject({
      url: "/api/settings/agents/librarian/limits",
      method: "PUT",
      body: { monthly_tokens: null, request_tokens: 2000 },
    });
  });

  it("shows the running cost, also without a price", () => {
    expect(runningCost(agent)).toBe("$1.50");
    expect(runningCost({ ...agent, cost: null })).toBe("1,000 tokens, no price");
    expect(runningCost({ ...agent, unpriced_calls: 1 })).toContain("calls without a price");
    expect(runningCost({ ...agent, calls: 0 })).toBe("not used");
  });
});
