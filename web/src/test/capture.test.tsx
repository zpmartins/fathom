import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CaptureBox } from "../components/CaptureBox";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("CaptureBox", () => {
  it("saves a to-do on Enter, then a note, and closes on Escape", async () => {
    const bodies: unknown[] = [];
    vi.stubGlobal("fetch", async (_url: string, init: RequestInit) => {
      const b = JSON.parse(String(init.body));
      bodies.push(b);
      const out = b.kind === "note"
        ? { kind: "note", text: b.text, owner: null, due: null, id: null }
        : { kind: "todo", text: "Send the budget", owner: "Ana Silva", due: "2026-12-11", id: "ab12" };
      return new Response(JSON.stringify(out), { status: 200 });
    });
    let saved = 0;
    let closed = false;
    render(<CaptureBox onClose={() => (closed = true)} onSaved={() => saved++} />);
    const box = screen.getByLabelText("What to capture");
    fireEvent.change(box, { target: { value: "Send the budget @ana by friday" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByText(/Send the budget/)).toBeTruthy();
    expect(screen.getByText(/due 2026-12-11/)).toBeTruthy();
    fireEvent.click(screen.getByText("Note"));
    fireEvent.change(box, { target: { value: "Lena is away in January" } });
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(saved).toBe(2));
    expect(bodies).toEqual([
      { text: "Send the budget @ana by friday" },
      { text: "Lena is away in January", kind: "note" },
    ]);
    fireEvent.keyDown(box, { key: "Escape" });
    expect(closed).toBe(true);
  });

  it("clips a web page, then files it with one turn", async () => {
    const calls: { url: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body));
      calls.push({ url, body });
      const out = url.endsWith("/clip/file")
        ? { thread_id: "clip-1", reply: "Filed.", interrupt: null }
        : { path: "raw/web/2026-12-16-cells.md", title: "Cells", url: body.url, chars: 900, commit: "abc" };
      return new Response(JSON.stringify(out), { status: 200 });
    });
    render(<CaptureBox onClose={() => {}} />);
    fireEvent.click(screen.getByText("Web page"));
    const box = screen.getByLabelText("What to capture");
    fireEvent.change(box, { target: { value: "https://example.com/cells" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByText(/Web page: Cells/)).toBeTruthy();
    fireEvent.click(screen.getByText("File into the wiki"));
    expect(await screen.findByText(/· filed/)).toBeTruthy();
    expect(calls.map((c) => [c.url.replace(/^.*\/api/, ""), c.body])).toEqual([
      ["/clip", { url: "https://example.com/cells" }],
      ["/clip/file", { path: "raw/web/2026-12-16-cells.md" }],
    ]);
  });
});
