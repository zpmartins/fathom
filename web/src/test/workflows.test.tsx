import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { WorkflowWaits } from "../components/WorkflowWaits";
import { RunPanel, WorkflowEditor, Workflows, type Run, type Workflow } from "../screens/settings/Workflows";

vi.mock("../components/mermaidRender", () => ({
  cachedDiagram: () => null,
  DIAGRAM_TEMPLATES: [],
  renderDiagram: async () => ({ svg: "<svg data-testid='svg'></svg>" }),
}));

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

const flow: Workflow = {
  name: "status",
  description: "Draft, check, file",
  input_label: "Which meeting?",
  steps: [
    { id: "draft", kind: "agent", agent: null, prompt: "Draft {{input}}", next: null },
    { id: "check", kind: "approval", text: "Read the draft", next: null },
  ],
  diagram: "flowchart TD\n  start --> draft",
};

const waiting: Run = {
  run_id: "workflow-status-1",
  workflow: "status",
  status: "waiting",
  started: "2026-12-22T10:00:00",
  input: "Kelp",
  results: [{ step: "draft", kind: "agent", agent: null, output: "the draft", thread: "t", report: null }],
  waiting: { kind: "approval", step: "check", text: "Read the draft", last: "the draft" },
  error: null,
  dry: false,
  diagram: "",
};

describe("Workflows", () => {
  it("lists workflows and runs one with its input", async () => {
    const calls = stub((c) =>
      c.method === "POST" ? waiting : { workflows: [flow], errors: [], agents: ["writer"], runs: [], waiting: 0 },
    );
    render(<Workflows />);
    expect(await screen.findByText("status")).toBeTruthy();
    fireEvent.change(screen.getByPlaceholderText("Which meeting?"), { target: { value: "Kelp" } });
    fireEvent.click(screen.getByText("Run"));
    expect(await screen.findByText("the draft")).toBeTruthy();
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.url).toBe("/api/workflows/status/run");
    expect(post.body).toEqual({ input: "Kelp", dry: false });
    expect(screen.getByText("Go on")).toBeTruthy();
  });

  it("goes on past a stop", async () => {
    const calls = stub(() => ({ ...waiting, status: "done", waiting: null }));
    const changed = vi.fn();
    render(<RunPanel run={waiting} onChange={changed} onClose={() => {}} />);
    fireEvent.click(screen.getByText("Go on"));
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(calls[0]).toMatchObject({ url: "/api/workflow-runs/workflow-status-1", body: { decision: "continue" } });
  });

  it("checks while drawing and saves a new workflow", async () => {
    const calls = stub((c) =>
      c.url.endsWith("/preview")
        ? c.body.data.steps.length > 2
          ? { ok: false, error: "step 'step3' has an empty prompt" }
          : { ok: true, error: null, diagram: "flowchart TD" }
        : { name: "x" },
    );
    const done = vi.fn();
    render(<WorkflowEditor initial={{ ...flow, name: "" }} isNew agents={["writer"]} onDone={done} />);
    fireEvent.change(screen.getByPlaceholderText("weekly-status"), { target: { value: "my-flow" } });
    await waitFor(() => expect((screen.getByText("Save") as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText("Add agent step"));
    expect(await screen.findByText("step 'step3' has an empty prompt")).toBeTruthy();
    expect((screen.getByText("Save") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getAllByLabelText("Remove step")[2]);
    await waitFor(() => expect((screen.getByText("Save") as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(done).toHaveBeenCalled());
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.url).toBe("/api/workflows/my-flow");
    expect(put.body.new).toBe(true);
    expect(put.body.data.steps.map((s: { id: string }) => s.id)).toEqual(["draft", "check"]);
  });

  it("shows runs at a stop in Waiting for you", async () => {
    let left = [waiting];
    const calls = stub((c) => {
      if (c.method === "POST") {
        left = [];
        return { ...waiting, status: "stopped", waiting: null };
      }
      return { runs: left };
    });
    const changed = vi.fn();
    render(<WorkflowWaits onChanged={changed} />);
    expect(await screen.findByText("the draft")).toBeTruthy();
    fireEvent.click(screen.getByText("Stop here"));
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ decision: "stop" });
    await waitFor(() => expect(screen.queryByText("the draft")).toBeNull());
  });
});
