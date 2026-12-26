import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Monitoring } from "../screens/settings/Monitoring";

const US = "https://api.smith.langchain.com";
const EU = "https://eu.api.smith.langchain.com";
const off = {
  enabled: false, endpoint: US, project: "fathom", api_key_env: "LANGSMITH_API_KEY", workspace_id: null,
  content: true, key_set: false, dummy: false, endpoints: { us: US, eu: EU },
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function serve(state = off) {
  const calls: { url: string; method: string; body: any }[] = [];
  let now = { ...state };
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body });
    if (url.endsWith("/test")) return new Response(JSON.stringify({ ok: true, detail: `${US} accepted the key` }), { status: 200 });
    if (method === "PUT") now = { ...now, ...body, api_key: undefined, key_set: now.key_set || !!body.api_key };
    return new Response(JSON.stringify(now), { status: 200 });
  });
  return calls;
}

const toggle = () => screen.getByLabelText("Send agent runs to LangSmith") as HTMLInputElement;

describe("Settings → Monitoring", () => {
  it("is off, says what would be sent, and needs a key to turn on", async () => {
    const calls = serve();
    render(<Monitoring />);
    const note = await screen.findByLabelText("What is sent");
    expect(note.textContent).toContain("text from your vault");
    expect(toggle().checked).toBe(false);
    expect(toggle().disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/API key/), { target: { value: " key-1 " } });
    fireEvent.change(screen.getByLabelText(/Where/), { target: { value: "eu" } });
    expect(note.textContent).toContain(EU);
    fireEvent.click(toggle());
    await screen.findByText("Monitoring is on from your next message.");
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.body).toEqual({ enabled: true, endpoint: EU, project: "fathom", workspace_id: null, content: true, api_key: "key-1" });
    await waitFor(() => expect((screen.getByLabelText(/API key/) as HTMLInputElement).value).toBe(""));
    expect(toggle().checked).toBe(true);
  });

  it("can send steps without text, and tests only what is saved", async () => {
    const calls = serve({ ...off, enabled: true, key_set: true });
    render(<Monitoring />);
    fireEvent.change(await screen.findByLabelText(/What to send/), { target: { value: "steps" } });
    expect(screen.getByLabelText("What is sent").textContent).toContain("No text of yours is sent");
    const test = () => screen.getByText("Test the key") as HTMLButtonElement;
    expect(test().disabled).toBe(true);
    fireEvent.click(screen.getByText("Save"));
    await screen.findByText("Saved.");
    expect(calls.find((c) => c.method === "PUT")!.body.content).toBe(false);
    await waitFor(() => expect(test().disabled).toBe(false));
    fireEvent.click(test());
    expect(await screen.findByText(`It works: ${US} accepted the key.`)).toBeTruthy();
  });

  it("asks for the address of another server", async () => {
    serve({ ...off, key_set: true });
    render(<Monitoring />);
    fireEvent.change(await screen.findByLabelText(/Where/), { target: { value: "own" } });
    expect(toggle().disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Address/), { target: { value: "https://ls.example.com/api/v1" } });
    expect(toggle().disabled).toBe(false);
  });
});
