import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, captureToken, forgetToken, hasToken, setToken, streamTurn } from "../api";

function sse(chunks: string[], status = 200): Response {
  const enc = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      chunks.forEach((s) => c.enqueue(enc.encode(s)));
      c.close();
    },
  });
  return new Response(body, { status, headers: { "Content-Type": "text/event-stream" } });
}

const json = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

describe("token", () => {
  it("takes the token from the URL fragment and removes it from the address bar", () => {
    window.history.replaceState(null, "", "/#token=abc%20def");
    captureToken();
    expect(localStorage.getItem("fathom-token")).toBe("abc def");
    expect(window.location.hash).toBe("");
  });

  it("set, check and forget", () => {
    expect(hasToken()).toBe(false);
    setToken("  t0k  ");
    expect(localStorage.getItem("fathom-token")).toBe("t0k");
    forgetToken();
    expect(hasToken()).toBe(false);
  });
});

describe("api", () => {
  it("sends the bearer token and a JSON body", async () => {
    setToken("tok");
    const fetch = vi.fn(async () => json({ ok: 1 }));
    vi.stubGlobal("fetch", fetch);
    await expect(api("/x", { method: "PUT", body: { a: 1 } })).resolves.toEqual({ ok: 1 });
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/x");
    expect(init.method).toBe("PUT");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer tok");
    expect(init.body).toBe('{"a":1}');
  });

  it("turns an error into ApiError with the server's detail", async () => {
    vi.stubGlobal("fetch", async () => json({ detail: "monthly model budget reached" }, 429));
    const err = (await api("/x").catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(429);
    expect(err.message).toBe("monthly model budget reached");
  });

  it("a 401 asks for the token again", async () => {
    vi.stubGlobal("fetch", async () => json({ detail: "bad token" }, 401));
    const seen = vi.fn();
    window.addEventListener("fathom-unauthorized", seen);
    await api("/x").catch(() => undefined);
    window.removeEventListener("fathom-unauthorized", seen);
    expect(seen).toHaveBeenCalledOnce();
  });

  it("a late 401 for an older token does not lock out the token typed since", async () => {
    setToken("wrong");
    let answer: (r: Response) => void = () => undefined;
    vi.stubGlobal("fetch", () => new Promise<Response>((r) => (answer = r)));
    const seen = vi.fn();
    window.addEventListener("fathom-unauthorized", seen);
    const late = api("/x").catch(() => undefined);
    setToken("right"); // typed while the first request was still out
    answer(json({ detail: "bad token" }, 401));
    await late;
    window.removeEventListener("fathom-unauthorized", seen);
    expect(seen).not.toHaveBeenCalled();
    expect(hasToken()).toBe(true);
  });
});

describe("streamTurn", () => {
  it("passes each step on and returns the final result, across split chunks", async () => {
    const fetch = vi.fn(async () =>
      sse([
        'data: {"type":"tool_call","id":"1","name":"search","args":{},"depth":0}\n\nda',
        'ta: {"type":"reply","id":"r","text":"Hel"}\n\n: keep-alive\n\n',
        'data: {"type":"done","thread_id":"t","messages":[],"pending":[],"stopped":false}\n\n',
      ]),
    );
    vi.stubGlobal("fetch", fetch);
    const events: string[] = [];
    const out = await streamTurn("/threads/t/messages", { text: "hi" }, (e) => events.push(e.type));
    expect(events).toEqual(["tool_call", "reply"]);
    expect(out.stopped).toBe(false);
    expect((fetch.mock.calls[0] as unknown as [string])[0]).toBe("/api/threads/t/messages?stream=true");
  });

  it("an error event becomes ApiError", async () => {
    vi.stubGlobal("fetch", async () => sse(['data: {"type":"error","status":429,"detail":"budget"}\n\n']));
    const err = (await streamTurn("/x?a=1", {}, () => undefined).catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect([err.status, err.message]).toEqual([429, "budget"]);
  });

  it("a stream that ends early says so", async () => {
    vi.stubGlobal("fetch", async () => sse(['data: {"type":"reply","id":"r","text":"x"}\n\n']));
    await expect(streamTurn("/x", {}, () => undefined)).rejects.toThrow(/closed before the turn ended/);
  });
});
