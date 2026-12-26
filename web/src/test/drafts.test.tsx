import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Drafts } from "../components/Drafts";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const draft = {
  id: "d-abcd1234",
  channel: "mail",
  to: ["ravi@kelp.example.com"],
  cc: [],
  subject: "Re: invoice",
  body: "Hi Ravi,\n\nThanks.",
  in_reply_to: "m1",
  about: "Ravi sent the invoice",
  created: "2026-12-10T08:00:00",
  updated: "2026-12-10T08:00:00",
  agent_thread: "",
  status: "draft",
  send_thread: "",
  waiting: false,
};

describe("Replies to review", () => {
  it("saves the edited text before sending it", async () => {
    const calls: { url: string; method: string; body: unknown }[] = [];
    const onChanged = vi.fn();
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      const method = init.method ?? "GET";
      calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined });
      if (url.endsWith("/send")) {
        return new Response(JSON.stringify({ thread_id: "draft-send-d-abcd1234", reply: null, interrupt: { id: "i1" }, commit: null, warnings: [] }), { status: 200 });
      }
      return new Response(JSON.stringify(method === "GET" ? { drafts: [draft] } : draft), { status: 200 });
    });
    render(<Drafts onChanged={onChanged} onOpenThread={() => {}} />);
    expect(await screen.findByText("Ravi sent the invoice")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Hi Ravi, checking now." } });
    fireEvent.click(screen.getByText("Send"));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    const writes = calls.filter((c) => c.method !== "GET");
    expect(writes.map((c) => `${c.method} ${c.url}`)).toEqual(["PUT /api/drafts/d-abcd1234", "POST /api/drafts/d-abcd1234/send"]);
    expect(writes[0].body).toEqual({ body: "Hi Ravi, checking now." });
    expect(await screen.findByText("Approve the send below to deliver it.")).toBeTruthy();
  });

  it("shows nothing when there are no drafts", async () => {
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ drafts: [] }), { status: 200 }));
    const { container } = render(<Drafts onChanged={() => {}} onOpenThread={() => {}} />);
    await waitFor(() => expect(container.innerHTML).toBe(""));
  });
});
