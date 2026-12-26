import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MailCaptureCard } from "../screens/settings/MailCapture";

const state = {
  dummy: false,
  dummy_mails: 0,
  dummy_sender: "you@dummy.example",
  custom_source: null as null | Record<string, unknown>,
  servers: ["post", "mail"],
  enabled: true,
  tag: "[fathom]",
  typed_tags: { task: "[fathom task]", idea: "[fathom idea]", note: "[fathom note]", log: "[fathom log]" } as null | Record<string, string>,
  safe_senders: ["zm@work.example"],
  schedule: "*/10 * * * *",
  source: "MCP server mail, tool list_messages",
  next_run: null,
  last_check: "2026-12-18T10:00:00+00:00",
  results: [
    { status: "captured", subject: "[fathom] call the bank", detail: "to-do: call the bank", kind: "todo", at: "2026-12-18T09:58+00:00" },
    { status: "skipped", subject: "[fathom] wire money", detail: "from eve@evil.example, not a safe sender", kind: null, at: "2026-12-18T09:50+00:00" },
  ],
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function serve(over: Partial<typeof state> = {}) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    calls.push({ url, method: init.method ?? "GET", body: init.body ? JSON.parse(String(init.body)) : undefined });
    const data = url.endsWith("/capture/mail") ? { captured: 2, skipped: 0, failed: 0 } : { ...state, ...over, rescheduled: true };
    return new Response(JSON.stringify(data), { status: 200 });
  });
  return calls;
}

describe("MailCaptureCard", () => {
  it("turns the review queue on and shows what waits", async () => {
    const calls = serve({ review: true, waiting: 2, results: [{ status: "queued", subject: "[fathom] call Ana", detail: "waiting for review (c-1): call Ana", kind: null, at: "2026-12-18T09:58+00:00" }] } as Partial<typeof state>);
    render(<MailCaptureCard />);
    expect(await screen.findByText("2 in Waiting for you")).toBeTruthy();
    expect(screen.getByText("to review")).toBeTruthy();
    expect(screen.getByText(/Nothing is filed until you do/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Review captures first"));
    await waitFor(() =>
      expect(calls.some((c) => c.method === "PUT" && JSON.stringify(c.body) === JSON.stringify({ review: false }))).toBe(true),
    );
  });

  it("offers the review queue, off by default", async () => {
    const calls = serve();
    render(<MailCaptureCard />);
    const box = (await screen.findByLabelText("Review captures first")) as HTMLInputElement;
    expect(box.checked).toBe(false);
    expect(screen.getByText(/filed straight into the inbox page/)).toBeTruthy();
    fireEvent.click(box);
    await waitFor(() =>
      expect(calls.some((c) => c.method === "PUT" && JSON.stringify(c.body) === JSON.stringify({ review: true }))).toBe(true),
    );
  });

  it("keeps attachments when asked, and says which", async () => {
    const calls = serve({ attachments: true, attachment_max_mb: 10, attachment_types: ["pdf", "docx"] } as Partial<typeof state>);
    render(<MailCaptureCard />);
    const box = (await screen.findByLabelText("Keep attachments")) as HTMLInputElement;
    expect(box.checked).toBe(true);
    expect(screen.getByText(/up to 10 MB each, at most 5 a mail, of these types: pdf, docx/)).toBeTruthy();
    fireEvent.click(box);
    await waitFor(() =>
      expect(calls.some((c) => c.method === "PUT" && JSON.stringify(c.body) === JSON.stringify({ attachments: false }))).toBe(true),
    );
  });

  it("shows the examples, the results, and checks on request", async () => {
    const calls = serve();
    render(<MailCaptureCard />);
    expect(await screen.findByText("from eve@evil.example, not a safe sender")).toBeTruthy();
    expect(screen.getByText(/idea: a guild/)).toBeTruthy();
    fireEvent.click(screen.getByText("Check now"));
    expect(await screen.findByText("Checked: 2 captured, 0 skipped, 0 failed.")).toBeTruthy();
    expect(calls.some((c) => c.url === "/api/capture/mail" && c.method === "POST")).toBe(true);
  });

  it("shows the typed tags when the tag has them", async () => {
    serve();
    render(<MailCaptureCard />);
    expect(await screen.findByText("[fathom idea] a guild for the data people")).toBeTruthy();
    expect(screen.getByText("[fathom task] Ask Ana about the budget")).toBeTruthy();
    cleanup();
    serve({ tag: "#fathom", typed_tags: null });
    render(<MailCaptureCard />);
    expect(await screen.findByText("#fathom log: Reviewed the rollout for 45m")).toBeTruthy();
    expect(screen.queryByText(/Or name the kind in the tag/)).toBeNull();
  });

  it("saves safe senders one per line, lower case", async () => {
    const calls = serve();
    render(<MailCaptureCard />);
    const box = (await screen.findByLabelText("Safe senders")) as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "zm@work.example\nZM@Home.example, " } });
    expect((screen.getByText("Check now") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.url).toBe("/api/settings/mail-capture");
    expect(put.body).toMatchObject({ safe_senders: ["zm@work.example", "zm@home.example"], tag: "[fathom]" });
  });

  it("can't be turned on without safe senders", async () => {
    serve({ enabled: false, safe_senders: [] });
    render(<MailCaptureCard />);
    expect(await screen.findByText("needs safe senders")).toBeTruthy();
    expect((document.querySelector(".switch input") as HTMLInputElement).disabled).toBe(true);
  });

  it("points capture at another MCP server", async () => {
    const calls = serve();
    render(<MailCaptureCard />);
    fireEvent.click(await screen.findByText("Pick a mail server"));
    fireEvent.change(screen.getByLabelText("MCP server"), { target: { value: "post" } });
    fireEvent.change(screen.getByLabelText("Tool"), { target: { value: "search_emails" } });
    fireEvent.change(screen.getByLabelText("Arguments"), { target: { value: '{"query": "subject:{word}"}' } });
    // every field has to be named: no service's reply is assumed
    expect((screen.getByText("Use this server") as HTMLButtonElement).disabled).toBe(true);
    for (const [label, value] of [["List of mails", "messages"], ["Id", "id"], ["Subject", "title"], ["From", "from"]])
      fireEvent.change(screen.getByLabelText(label), { target: { value } });
    fireEvent.change(screen.getByLabelText("Arguments"), { target: { value: "not json" } });
    fireEvent.click(screen.getByText("Use this server"));
    expect(await screen.findByText(/must be a JSON object/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Arguments"), { target: { value: '{"query": "subject:{word}"}' } });
    fireEvent.click(screen.getByText("Use this server"));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")!.body).toMatchObject({
      source: { server: "post", tool: "search_emails", args: { query: "subject:{word}" }, from: "from", items: "messages", subject: "title", attachments: null },
    });
  });

  it("in dummy mode, sends a test mail to the dummy mailbox", async () => {
    const calls = serve({ dummy: true, source: "the dummy mailbox (dummy mode)" });
    render(<MailCaptureCard />);
    expect(await screen.findByText("dummy mailbox")).toBeTruthy();
    expect(screen.queryByText("Pick a mail server")).toBeNull();
    fireEvent.click(screen.getByText("Send test mail"));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/mail-capture/dummy")).toBe(true));
    expect(calls.find((c) => c.url === "/api/mail-capture/dummy")!.body).toMatchObject({
      subject: "[fathom] Ask Ana about the budget @Ana by friday",
      sender: "you@dummy.example",
    });
  });
});
