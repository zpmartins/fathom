import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Agents } from "../screens/settings/Agents";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

type Call = { url: string; method: string; body: any };

const researcher = {
  name: "researcher",
  description: "Looks things up",
  model: null,
  enabled: true,
  tools: [],
  skills: [],
  mcp_expose: false,
  prompt: "Research.",
  prompt_editable: true,
  source: "custom",
  in_user_dir: true,
  has_tools_py: false,
  plugin: null,
};

function stub(on: boolean, exposed = false) {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const c = { url, method: init.method ?? "GET", body: init.body ? JSON.parse(String(init.body)) : undefined };
    calls.push(c);
    let data: unknown = {};
    if (url === "/api/settings/agents")
      data = { agents: [{ ...researcher, mcp_expose: exposed }], errors: [], tools: [], default_model: "main", mcp_servers: [], mcp_agents_on: on };
    if (url === "/api/settings/models") data = { models: [] };
    if (url.startsWith("/api/settings/remote-agents")) data = { agents: [] };
    return new Response(JSON.stringify(data), { status: 200 });
  });
  return calls;
}

describe("Offer an agent to other tools (F-012)", () => {
  it("saves the switch and says how other tools reach it", async () => {
    const calls = stub(true);
    render(<Agents />);
    fireEvent.click(await screen.findByText("researcher"));
    fireEvent.click(screen.getByLabelText("Offer to other tools"));
    expect(screen.getByText(/after Fathom restarts/)).toBeTruthy();
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.url).toBe("/api/settings/agents/researcher");
    expect(put.body.mcp_expose).toBe(true);
  });

  it("marks an offered agent and says when the agents group is off", async () => {
    stub(false, true);
    render(<Agents />);
    expect(await screen.findByText("MCP")).toBeTruthy();
    fireEvent.click(screen.getByText("researcher"));
    expect(screen.getByText(/Other tools cannot reach it yet/)).toBeTruthy();
  });
});
