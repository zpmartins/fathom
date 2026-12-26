import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Models } from "../screens/settings/Models";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const base = {
  base_url: null,
  api_key_env: null,
  key_env: "ANTHROPIC_API_KEY",
  key_set: true,
  kind: "chat",
  provider: "anthropic",
};
const data = {
  providers: ["anthropic", "openai", "openai-compatible"],
  models: [
    { ...base, name: "fast", model: "claude-haiku-5-5", default: false, used_by: [] },
    { ...base, name: "main", model: "claude-sonnet-5-5", default: true, used_by: ["default", "agent librarian"] },
    {
      ...base,
      name: "embedding",
      provider: "openai-compatible",
      model: "nomic-embed-text",
      kind: "embedding",
      base_url: "http://localhost:11434/v1",
      key_env: null,
      key_set: null,
      default: false,
      used_by: ["search"],
    },
  ],
};

function stub() {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined });
    return new Response(JSON.stringify(data), { status: 200 });
  });
  return calls;
}

describe("Settings → Keys & models → Models", () => {
  it("lists profiles, what uses them, and offers only chat models as the default", async () => {
    stub();
    render(<Models />);
    expect(await screen.findByText("used by the default, agent librarian")).toBeTruthy();
    expect(screen.getByText("not used")).toBeTruthy();
    const select = screen.getByLabelText("Default model") as HTMLSelectElement;
    expect(select.value).toBe("main");
    expect([...select.options].map((o) => o.value)).toEqual(["fast", "main"]);
    // a model in use cannot be removed
    const removes = screen.getAllByText("Remove") as HTMLButtonElement[];
    expect(removes.map((b) => b.disabled)).toEqual([false, true, true]);
  });

  it("changes the default", async () => {
    const calls = stub();
    render(<Models />);
    const select = (await screen.findByLabelText("Default model")) as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "fast" } });
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")).toMatchObject({
      url: "/api/settings/default-model",
      body: { name: "fast" },
    });
  });

  it("adds a local model with its server address", async () => {
    const calls = stub();
    render(<Models />);
    fireEvent.click(await screen.findByText("Add model"));
    const form = screen.getByRole("form", { name: "New model" });
    fireEvent.change(form.querySelector("input[placeholder='fast']")!, { target: { value: "local" } });
    fireEvent.change(screen.getByLabelText(/^Provider/), { target: { value: "openai-compatible" } });
    fireEvent.change(screen.getByLabelText(/^Model/), { target: { value: "qwen3:32b" } });
    const add = screen.getAllByText("Add model").find((b) => b.closest("form")) as HTMLButtonElement;
    expect(add.disabled).toBe(true); // needs the server address
    fireEvent.change(screen.getByLabelText(/^Server address/), { target: { value: "http://localhost:11434/v1" } });
    fireEvent.change(screen.getByLabelText(/^Key variable/), { target: { value: "OLLAMA_KEY" } });
    expect(add.disabled).toBe(false);
    fireEvent.click(add);
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(calls.find((c) => c.method === "POST")).toMatchObject({
      url: "/api/settings/models",
      body: {
        name: "local",
        provider: "openai-compatible",
        model: "qwen3:32b",
        base_url: "http://localhost:11434/v1",
        api_key_env: "OLLAMA_KEY",
        kind: "chat",
      },
    });
  });

  it("edits a profile in place", async () => {
    const calls = stub();
    render(<Models />);
    fireEvent.click((await screen.findAllByText("Edit"))[0]);
    const model = screen.getByLabelText(/^Model/) as HTMLInputElement;
    expect(model.value).toBe("claude-haiku-5-5");
    fireEvent.change(model, { target: { value: "claude-haiku-6" } });
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")).toMatchObject({
      url: "/api/settings/models/fast",
      body: { provider: "anthropic", model: "claude-haiku-6", base_url: null, api_key_env: null },
    });
  });
});
