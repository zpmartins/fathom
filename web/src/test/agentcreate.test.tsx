import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AgentStart, type AgentDraft } from "../screens/settings/AgentCreate";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const kit = { tools: ["files", "search", "actions"], mcp_servers: ["mail"], default_model: "main", names: ["librarian"] };

const draft: AgentDraft = {
  name: "release-notes",
  description: "Write release notes from merged tickets.",
  tools: ["search", "files", "mcp:issues?"],
  model: null,
  prompt: "You are the release-notes agent. Your job: write release notes.",
  schedule: "0 16 * * 5",
  schedule_text: "every Friday at 16:00",
  task: "Use the release-notes agent: write release notes.",
  approvals: [
    { tool: "*get*", source: "mcp:issues", agent: "release-notes", decision: "allow", why: "Let it read." },
    { tool: "*send*", source: "mcp:issues", agent: "release-notes", decision: "deny" },
  ],
  notes: ["Add a server for issues."],
  template: "reporter",
  origin: "words",
  request: "every Friday at 4pm write release notes from tickets",
};

function stub() {
  const calls: { url: string; method: string; body: any }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body });
    let out: unknown = {};
    if (url.endsWith("/templates")) out = { templates: [{ id: "writer", label: "Writer", hint: "Writes pages.", tools: ["files"], schedule: null }] };
    else if (url.endsWith("/drafts")) out = { drafts: [] };
    else if (url.endsWith("/draft")) out = draft;
    else if (url.endsWith("/create")) out = { agent: { name: body.draft.name }, routine: "x", rules: 1 };
    return new Response(JSON.stringify(out), { status: 200 });
  });
  return calls;
}

describe("Settings → Agents → New agent", () => {
  it("drafts from plain words, then creates what the owner kept", async () => {
    const calls = stub();
    const created = vi.fn();
    render(<AgentStart kit={kit} models={[]} onCreated={created} onCancel={() => {}} />);
    fireEvent.change(screen.getByLabelText(/What should the agent do/), {
      target: { value: "every Friday at 4pm write release notes from tickets" },
    });
    fireEvent.click(screen.getByText("Draft it"));
    expect(await screen.findByText("Review the new agent")).toBeTruthy();
    expect(screen.getByText("Add a server for issues.")).toBeTruthy();
    expect(calls.find((c) => c.url.endsWith("/draft"))?.body).toEqual({
      text: "every Friday at 4pm write release notes from tickets",
      ai: false,
    });
    // rename: the prompt and the routine's task follow
    fireEvent.change(screen.getByDisplayValue("release-notes"), { target: { value: "notes-scribe" } });
    // drop the second approval rule
    fireEvent.click(screen.getAllByRole("checkbox").filter((c) => (c as HTMLInputElement).checked).at(-1)!);
    fireEvent.click(screen.getByText("Create agent"));
    // a slow CI runner can take more than the default second to get here
    await waitFor(() => expect(created).toHaveBeenCalledWith("notes-scribe"), { timeout: 5000 });
    const sent = calls.find((c) => c.url.endsWith("/create"))!.body.draft;
    expect(sent.name).toBe("notes-scribe");
    expect(sent.prompt).toContain("the notes-scribe agent");
    expect(sent.task).toBe("Use the notes-scribe agent: write release notes.");
    expect(sent.schedule).toBe("0 16 * * 5");
    expect(sent.approvals.map((r: { tool: string }) => r.tool)).toEqual(["*get*"]);
    expect(sent.notes).toBeUndefined();
  });

  it("refuses a name that is taken and starts from a template", async () => {
    const calls = stub();
    render(<AgentStart kit={kit} models={[]} onCreated={() => {}} onCancel={() => {}} />);
    fireEvent.click(await screen.findByText("Writer"));
    await screen.findByText("Review the new agent");
    expect(calls.find((c) => c.url.endsWith("/draft"))?.body).toEqual({ template: "writer", about: "" });
    fireEvent.change(screen.getByDisplayValue("release-notes"), { target: { value: "librarian" } });
    expect(screen.getByText("An agent with this name exists.")).toBeTruthy();
    expect((screen.getByText("Create agent") as HTMLButtonElement).disabled).toBe(true);
  });
});
