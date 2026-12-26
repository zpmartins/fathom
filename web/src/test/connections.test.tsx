import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConnectionsCard } from "../screens/settings/Connections";

const field = (key: string, label: string, optional = false) => ({ key, label, hint: "", optional });
const part = (name: string, label: string, fields = [] as ReturnType<typeof field>[], optional = false) => ({ name, label, values: "{key}", optional, fields });
const state = {
  servers: [{ name: "tracker", tools: ["issue_read", "issue_write"] }, { name: "agenda", tools: [] }],
  jobs: [
    { id: "calendar", title: "Calendar", about: "Adds events.", parts: [part("", "Tool that creates an event")], fields: [], value: { server: "agenda", tool: "add", args: { title: "{subject}" } } },
    {
      id: "issues",
      title: "Issue tracker",
      about: "Reads issues.",
      parts: [part("get", "Read", [field("status", "Status name"), field("category", "Status group", true)]), part("transitions", "Moves", [field("category", "Leads to")], true), part("transition", "Move")],
      fields: [field("done", "Statuses that mean done")],
      value: null,
    },
  ],
  downloads: [],
  drafts: { mail_server: "mail", chat_server: "chat" },
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function serve() {
  const puts: unknown[] = [];
  vi.stubGlobal("fetch", async (_url: string, init: RequestInit) => {
    if (init.method === "PUT") puts.push(JSON.parse(String(init.body)));
    return new Response(JSON.stringify(state), { status: 200 });
  });
  return puts;
}
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("ConnectionsCard", () => {
  it("connects any tracker by its server, tools and reply fields", async () => {
    const puts = serve();
    const changed = vi.fn();
    render(<ConnectionsCard onChanged={changed} />);
    fireEvent.click(await screen.findByLabelText("Connect Issue tracker"));
    type("MCP server", "tracker");
    type("Read: tool", "issue_read");
    type("Read: arguments", "nope");
    fireEvent.click(screen.getByText("Save"));
    expect(await screen.findByText(/must be a JSON object/)).toBeTruthy();
    type("Read: arguments", '{"id": "{key}"}');
    type("Read: Status name", "state");
    fireEvent.click(screen.getByText("Save"));
    expect(await screen.findByText("Move: pick the tool.")).toBeTruthy();
    type("Move: tool", "issue_write");
    type("Statuses that mean done", "Closed, Won't do");
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(changed).toHaveBeenCalled());
    // what is optional and empty is left out
    expect(puts).toEqual([
      {
        job: "issues",
        value: { server: "tracker", get: { tool: "issue_read", args: { id: "{key}" }, status: "state" }, transition: { tool: "issue_write", args: {} }, done: ["Closed", "Won't do"] },
      },
    ]);
  });

  it("shows what is connected and disconnects it", async () => {
    const puts = serve();
    const { container } = render(<ConnectionsCard />);
    await screen.findByText("Calendar");
    const row = within(container.querySelector('[data-job="calendar"]') as HTMLElement);
    expect(row.getByText("agenda")).toBeTruthy();
    fireEvent.click(row.getByText("Change"));
    expect((screen.getByLabelText("Tool that creates an event: arguments") as HTMLInputElement).value).toBe('{"title":"{subject}"}');
    fireEvent.click(row.getByText("Disconnect"));
    await waitFor(() => expect(puts).toEqual([{ job: "calendar", value: null }]));
  });

  it("sets the tool that fetches files", async () => {
    const puts = serve();
    render(<ConnectionsCard />);
    fireEvent.click(await screen.findByLabelText("Connect Received files"));
    type("MCP server", "agenda");
    type("File tool", "get_file");
    type("File argument", "id");
    type("File bytes", "data");
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(puts).toEqual([{ downloads: [{ server: "agenda", tool: "get_file", arg: "id", content: "data", about: "" }] }]));
  });
});
