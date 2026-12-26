import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ModelProfile } from "../screens/settings/Models";
import { SearchModel } from "../screens/settings/SearchModel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const choice = { ask_url: true, base_url: "", hint: "", key_url: "", example: "x", provider: "openai-compatible" };
const choices = [
  { ...choice, id: "ollama", label: "Ollama", key: "none", base_url: "http://localhost:11434/v1" },
  { ...choice, id: "compatible", label: "Any OpenAI-compatible server", key: "optional" },
];
const profile = {
  provider: "openai-compatible", base_url: null, api_key_env: null, key_env: null, key_set: null, default: false, used_by: [],
};
const models: ModelProfile[] = [
  { ...profile, name: "main", model: "large", kind: "chat" },
  { ...profile, name: "embedding", model: "nomic-embed-text", kind: "embedding" },
];

function stub(state: string, profileName: string | null = "embedding") {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined });
    const out = url.endsWith("/check")
      ? { ok: true, message: "2 models.", models: ["bge-m3", "chat"], suggested: ["bge-m3"] }
      : url.endsWith("/setup")
        ? { saved: { name: "embedding", key_env: null, key_set: false, removed: [], price_removed: false } }
        : { profile: profileName, choices, index: { state, pages: 3, note: "", building: false } };
    return new Response(JSON.stringify(out), { status: 200 });
  });
  return calls;
}

describe("Settings → Search model", () => {
  it("offers only embedding models, and turns meaning off", async () => {
    const calls = stub("ready");
    const changed = vi.fn();
    render(<SearchModel models={models} onChanged={changed} />);
    const select = (await screen.findByLabelText("Search with")) as HTMLSelectElement;
    expect([...select.options].map((o) => o.value)).toEqual(["", "embedding"]);
    expect(screen.getByText(/fits this model \(3 documents\)/)).toBeTruthy();
    expect(screen.queryByText("Build the index now")).toBeNull();
    fireEvent.change(select, { target: { value: "" } });
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(calls.find((c) => c.method === "PUT")).toMatchObject({ url: "/api/settings/search", body: { name: null } });
  });

  it("builds an index made with another model", async () => {
    const calls = stub("outdated");
    render(<SearchModel models={models} onChanged={() => {}} />);
    fireEvent.click(await screen.findByText("Build the index now"));
    expect(await screen.findByText("The search index is built.")).toBeTruthy();
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/search/reindex"))).toBe(true);
  });

  it("sets up a remote model and says what is sent there", async () => {
    const calls = stub("empty");
    render(<SearchModel models={models} onChanged={() => {}} />);
    fireEvent.click(await screen.findByText("Set up the search model"));
    expect(screen.getByText(/replaces the search model, embedding.*chat model stays/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText(/Ollama/));
    expect(screen.getByText(/stays on this computer/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText(/Any OpenAI-compatible/));
    fireEvent.change(screen.getByLabelText(/^Server address/), { target: { value: "https://v.example.com/v1" } });
    expect(screen.getByText(/sends this server the text of your pages/)).toBeTruthy();
    fireEvent.click(screen.getByText("Check and list its models"));
    fireEvent.click(await screen.findByRole("button", { name: "bge-m3" }));
    expect(screen.queryByRole("button", { name: "chat" })).toBeNull();
    fireEvent.click(screen.getByText("Save and use it"));
    expect(await screen.findByText(/The search model \(embedding\) is now bge-m3/)).toBeTruthy();
    expect(calls.find((c) => c.url.endsWith("/setup"))!.body).toEqual({
      provider: "openai-compatible", base_url: "https://v.example.com/v1", api_key: null, kind: "embedding", model: "bge-m3", key_needed: false,
    });
  });
});
