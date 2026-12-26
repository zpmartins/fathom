import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToolSettings, type ToolRow, type ToolTable } from "../screens/settings/McpTools";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const row = (over: Partial<ToolRow>): ToolRow => ({
  name: "list_issues",
  description: "List issues in a project",
  permission: null,
  was: null,
  state: "unset",
  gone: false,
  first_seen: "2026-12-17T10:00:00+00:00",
  last_seen: "2026-12-17T10:00:00+00:00",
  set_at: null,
  set_by: null,
  suggested: "allow",
  suggested_by: "source=mcp:tracker tool=*list*",
  decision: "ask",
  reason: "mcp:tracker list_issues has no setting yet: it asks",
  ...over,
});

function serve(table: ToolTable) {
  const calls: { url: string; method: string; body: { permissions: Record<string, string | null> } | undefined }[] = [];
  let current = table;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body });
    if (method === "PUT") {
      current = {
        ...current,
        tools: current.tools.map((t) =>
          t.name in body.permissions
            ? { ...t, permission: body.permissions[t.name], state: body.permissions[t.name] ? "set" : "unset", was: null }
            : t,
        ),
      };
    }
    return new Response(JSON.stringify(current), { status: 200 });
  });
  return calls;
}

describe("ToolSettings", () => {
  it("shows each tool's state and saves a choice", async () => {
    const calls = serve({
      server: "tracker",
      listed_at: "2026-12-17T10:00:00+00:00",
      tools: [
        row({}),
        row({ name: "add_comment", description: "Comment on an issue", permission: "ask", state: "set", suggested: "ask", decision: "ask" }),
        row({ name: "delete_issue", description: "Delete an issue", state: "changed", was: "allow", suggested: "deny" }),
        row({ name: "old_tool", gone: true }),
      ],
    });
    const changed = vi.fn();
    render(<ToolSettings server="tracker" onChanged={changed} />);
    expect(await screen.findByText("list_issues")).toBeTruthy();
    expect(screen.getByText("not set, asks")).toBeTruthy();
    expect(screen.getByText("changed, asks")).toBeTruthy();
    expect(screen.getByText("no longer offered")).toBeTruthy();
    expect(screen.getByText("1 ask")).toBeTruthy();
    expect(screen.getByText("2 not set")).toBeTruthy();

    const group = screen.getByRole("radiogroup", { name: "Setting for list_issues" });
    fireEvent.click(group.querySelector("button.allow")!);
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.url).toContain("/settings/mcp/tracker/tools");
    expect(put.body).toEqual({ permissions: { list_issues: "allow" } });
    expect(await screen.findByText("1 run")).toBeTruthy();
    expect(changed).toHaveBeenCalled();
  });

  it("applies the rules' suggestions only to tools not set, and sets the rest to ask", async () => {
    const calls = serve({
      server: "tracker",
      listed_at: null,
      tools: [row({}), row({ name: "add_comment", permission: "ask", state: "set" }), row({ name: "delete_issue", state: "changed", was: "allow", suggested: "deny" })],
    });
    render(<ToolSettings server="tracker" />);
    fireEvent.click(await screen.findByText("Use suggestions"));
    await waitFor(() => expect(calls.filter((c) => c.method === "PUT").length).toBe(1));
    expect(calls.find((c) => c.method === "PUT")!.body).toEqual({ permissions: { list_issues: "allow", delete_issue: "deny" } });
  });

  it("says how to list the tools when none are recorded", async () => {
    serve({ server: "tracker", listed_at: null, tools: [] });
    render(<ToolSettings server="tracker" />);
    expect(await screen.findByText(/No tools recorded yet/)).toBeTruthy();
  });
});
