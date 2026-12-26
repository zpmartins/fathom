import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Models } from "../screens/settings/Models";
import { savedText } from "../screens/settings/ModelSetup";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const choice = { ask_url: true, base_url: "", hint: "", key_url: "", example: "my-model", provider: "openai-compatible" };
const choices = [
  { ...choice, id: "compatible", label: "Any OpenAI-compatible server", key: "optional" },
  { ...choice, id: "ollama", label: "Ollama", key: "none", base_url: "http://localhost:11434/v1" },
  { ...choice, id: "anthropic", label: "Anthropic (Claude)", key: "needed", ask_url: false, provider: "anthropic" },
];
const main = {
  name: "main", provider: "openai-compatible", model: "", kind: "chat", base_url: null,
  api_key_env: null, key_env: null, key_set: null, default: true, used_by: ["default"],
};
const saved = { name: "main", key_env: "MODEL_API_KEY", key_set: true, removed: [], price_removed: false };

function stub(problem: string | null) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  const data = { providers: ["openai-compatible"], choices, problem, models: [{ ...main, model: problem ? "" : "large" }] };
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    calls.push({ url, method: init.method ?? "GET", body: init.body ? JSON.parse(String(init.body)) : undefined });
    const out = url.endsWith("/check")
      ? { ok: true, message: "llm.example.com answered: 2 models.", models: ["large", "small"] }
      : url.endsWith("/setup")
        ? { ...data, saved }
        : data;
    return new Response(JSON.stringify(out), { status: 200 });
  });
  return calls;
}

describe("Set up a model", () => {
  it("opens by itself when no model is set up, asks address and key, lists models and saves", async () => {
    const calls = stub("missing");
    render(<Models />);
    fireEvent.click(await screen.findByLabelText(/Any OpenAI-compatible server/));
    const checkBtn = screen.getByText("Check and list its models") as HTMLButtonElement;
    expect(checkBtn.disabled).toBe(true); // needs the address
    fireEvent.change(screen.getByLabelText(/^Server address/), { target: { value: "https://llm.example.com/v1" } });
    fireEvent.change(screen.getByLabelText(/^API key/), { target: { value: "sk-1" } });
    fireEvent.click(checkBtn);
    fireEvent.click(await screen.findByRole("button", { name: "small" }));
    fireEvent.click(screen.getByText("Save and use it"));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/setup"))).toBe(true));
    const server = { provider: "openai-compatible", base_url: "https://llm.example.com/v1", api_key: "sk-1" };
    expect(calls.find((c) => c.url.endsWith("/check"))!.body).toEqual(server);
    expect(calls.find((c) => c.url.endsWith("/setup"))!.body).toEqual({ ...server, model: "small", key_needed: false });
    expect(await screen.findByText(/is now small/)).toBeTruthy();
  });

  it("asks only for what each choice needs", async () => {
    stub("missing");
    render(<Models />);
    fireEvent.click(await screen.findByLabelText(/Ollama/));
    expect((screen.getByLabelText(/^Server address/) as HTMLInputElement).value).toBe("http://localhost:11434/v1");
    expect(screen.queryByLabelText(/^API key/)).toBeNull();
    fireEvent.click(screen.getByLabelText(/Anthropic/));
    expect(screen.queryByLabelText(/^Server address/)).toBeNull();
    expect(screen.getByLabelText(/^API key/)).toBeTruthy();
  });

  it("waits behind a button once a model is set up", async () => {
    stub(null);
    render(<Models />);
    fireEvent.click(await screen.findByRole("button", { name: "Set up a model" }));
    expect(screen.getByText(/This replaces the default model, main \(large\)/)).toBeTruthy();
    fireEvent.click(screen.getByText("Cancel"));
    expect(screen.queryByRole("form", { name: "Set up a model" })).toBeNull();
  });

  it("says what is left to do after a save", () => {
    expect(savedText({ ...saved, key_set: false, removed: ["fast"] }, "m")).toBe(
      "The default model (main) is now m. Its key is still to add: MODEL_API_KEY. Removed unused example models: fast.",
    );
  });
});
