import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Plugins } from "../screens/settings/Plugins";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const plugin = {
  name: "desk",
  title: "Service desk",
  description: "A service desk.",
  homepage: "https://example.com/desk",
  needs: "uv (uvx).",
  setup: "Create a personal access token.",
  settings: { desk_url: { help: "Its address" } },
  secrets: { DESK_TOKEN: { help: "Its token" } },
  servers: ["desk"],
  rules: [{ source: "mcp:desk", tool: "*delete*", decision: "deny" }],
  agents: ["work-tracker"],
  enabled: false,
  values: {},
  missing_secrets: ["DESK_TOKEN"],
};

describe("Settings → Integrations", () => {
  it("turns a plugin on with its settings and secrets", async () => {
    const calls: { url: string; method: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      const method = init.method ?? "GET";
      calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined });
      if (url === "/api/mail-capture") {
        const mail = { enabled: false, tag: "[fathom]", safe_senders: [], schedule: "*/10 * * * *", source: null, next_run: null, last_check: null, results: [] };
        return new Response(JSON.stringify(mail), { status: 200 });
      }
      return new Response(JSON.stringify(method === "POST" ? { missing_secrets: [] } : { plugins: [plugin] }), { status: 200 });
    });
    render(<Plugins />);
    fireEvent.click(await screen.findByText("Set up"));
    expect(screen.getByText("Create a personal access token.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("desk_url"), { target: { value: "https://desk.example.com" } });
    fireEvent.change(screen.getByLabelText("DESK_TOKEN"), { target: { value: "tok" } });
    fireEvent.click(screen.getByText("Turn on"));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(calls.find((c) => c.method === "POST")).toMatchObject({
      url: "/api/settings/plugins/desk",
      body: { settings: { desk_url: "https://desk.example.com" }, secrets: { DESK_TOKEN: "tok" }, replace: false },
    });
  });
});
