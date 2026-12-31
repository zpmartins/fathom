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

  it("asks before the chat's workflow replaces the definition, and undoes it", async () => {
    const proposal = {
      reply: "It drafts and waits for you.",
      workflow: { description: "New one", input_label: "", steps: [{ id: "write", kind: "agent", agent: null, prompt: "Write it", next: null }] },
      diagram: "flowchart TD",
      changes: ["added write (agent step)"],
      schedule: { schedule: "0 16 * * 5", input: "" },
      name: "from-chat",
      problem: null,
    };
    const calls = stub((c) =>
      c.url.endsWith("/assist") ? proposal : c.url.endsWith("/preview") ? { ok: true, error: null, diagram: "flowchart TD" } : { name: "x" },
    );
    const done = vi.fn();
    render(<WorkflowEditor initial={{ ...flow, name: "" }} isNew agents={[]} onDone={done} />);
    const box = screen.getByLabelText("Describe the workflow");
    fireEvent.change(box, { target: { value: "Draft it every Friday at 16:00" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByText("Replace the current definition?")).toBeTruthy();
    expect(calls.find((c) => c.url.endsWith("/assist"))!.body).toMatchObject({
      messages: [{ role: "user", text: "Draft it every Friday at 16:00" }],
      current: { description: "Draft, check, file" },
      name: null,
    });
    expect(screen.getByDisplayValue("Draft {{input}}")).toBeTruthy(); // not replaced yet
    fireEvent.click(screen.getByText("Replace it"));
    expect(screen.getByDisplayValue("Write it")).toBeTruthy();
    expect(screen.getByDisplayValue("from-chat")).toBeTruthy();
    fireEvent.click(screen.getByText("Undo"));
    expect(screen.getByDisplayValue("Draft {{input}}")).toBeTruthy();
    fireEvent.click(screen.getByText("Replace it"));
    expect(screen.getByText(/Saving also adds a schedule: runs at 16:00 on Fridays/)).toBeTruthy();
    await waitFor(() => expect((screen.getByText("Save") as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(done).toHaveBeenCalled());
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.url).toBe("/api/workflows/from-chat");
    expect(put.body).toMatchObject({ source: "chat", schedule: { schedule: "0 16 * * 5", input: "" } });
  });

  it("keeps the definition, and offers no undo that would lose later edits", async () => {
    const proposal = { reply: "Here.", workflow: { description: "", input_label: "", steps: [{ id: "write", kind: "agent", prompt: "Write it" }] }, diagram: "flowchart TD", changes: [], schedule: null, name: null, problem: null };
    stub((c) => (c.url.endsWith("/assist") ? proposal : { ok: true, error: null, diagram: "flowchart TD" }));
    render(<WorkflowEditor initial={flow} isNew={false} agents={[]} onDone={() => {}} />);
    const ask = async () => {
      fireEvent.change(screen.getByLabelText("Describe the workflow"), { target: { value: "Shorter" } });
      fireEvent.click(screen.getByText("Send"));
      await screen.findByText("Replace the current definition?");
    };
    await ask();
    fireEvent.click(screen.getByText("Keep mine"));
    expect(screen.getByText("Not used.")).toBeTruthy();
    expect(screen.getByDisplayValue("Draft {{input}}")).toBeTruthy();
    await ask();
    fireEvent.click(screen.getByText("Replace it"));
    expect(screen.getByText("Undo")).toBeTruthy();
    fireEvent.change(screen.getByDisplayValue("Write it"), { target: { value: "Write it well" } });
    expect(screen.queryByText("Undo")).toBeNull();
  });

  it("adds, switches off and removes a schedule", async () => {
    const timer = { id: "status-1a2b", workflow: "status", schedule: "0 9 * * 1", input: "Kelp", enabled: true, next_run: "2027-01-04T09:00:00", last_run: null, problem: null };
    const calls = stub((c) =>
      c.method === "GET" ? { workflows: [flow], errors: [], agents: [], runs: [], waiting: 0, schedules: [timer] } : { rescheduled: true },
    );
    render(<Workflows />);
    fireEvent.click(await screen.findByText("Runs at 09:00 on Mondays"));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ enabled: false }));
    fireEvent.click(await screen.findByText("Add a schedule"));
    fireEvent.click(screen.getByText("Weekdays 7:00"));
    fireEvent.change(screen.getByLabelText(/Which meeting\?/), { target: { value: "Tidepool" } });
    fireEvent.click(screen.getByText("Save schedule"));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")).toMatchObject({ url: "/api/workflows/status/schedules", body: { schedule: "0 7 * * 1-5", input: "Tidepool" } }));
    await waitFor(() => expect((screen.getByText("Remove") as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText("Remove"));
    await waitFor(() => expect(calls.find((c) => c.method === "DELETE")!.url).toBe("/api/workflow-schedules/status-1a2b"));
  });

  it("shows what changed in each version and restores one", async () => {
    vi.stubGlobal("confirm", () => true);
    const versions = [
      { n: 2, saved: "2026-12-30T10:00:00", source: "chat", note: "", changes: ["added check (approval stop)"] },
      { n: 1, saved: "2026-12-29T10:00:00", source: "screen", note: "", changes: ["the first version"] },
    ];
    const calls = stub((c) =>
      c.url.endsWith("/versions")
        ? { versions }
        : c.url.endsWith("/versions/2")
          ? { n: 2, text: "steps:", diagram: "", diff: "@@ -1 +1,2 @@\n steps:\n+- id: check" }
          : c.method === "POST"
            ? { ...flow, version: 3 }
            : { workflows: [{ ...flow, version: 2 }], errors: [], agents: [], runs: [], waiting: 0 },
    );
    render(<Workflows />);
    fireEvent.click(await screen.findByText("Versions"));
    expect(await screen.findByText("added check (approval stop)")).toBeTruthy();
    fireEvent.click(screen.getAllByText("Open")[0]);
    expect((await screen.findByText("+- id: check")).className).toBe("add");
    fireEvent.click(screen.getByText("Restore"));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")?.url).toBe("/api/workflows/status/versions/1/restore"));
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
