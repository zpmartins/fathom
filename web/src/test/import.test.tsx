import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Import } from "../screens/settings/Import";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const plan = {
  name: "Brain",
  style: "obsidian",
  notes: 2,
  attachments: 1,
  bytes: 2048,
  skipped: [{ path: "keys.md", reason: "holds a secret value (remove it, then import again)" }],
  sample: ["Daily/a.md", "b.md"],
};

function serve(imports: unknown[]) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    const body = init.body instanceof Blob ? "<file>" : init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body });
    let data: unknown = { imports };
    if (url.startsWith("/api/imports/upload")) data = { upload: "u".repeat(32), plan };
    else if (url === "/api/imports" && method === "POST") data = { batch: "brain", notes: 2, path: "raw/imports/brain" };
    else if (url === "/api/imports/next")
      data = { thread_id: "t1", reply: "Ingested a.md", interrupt: null, commit: "abc", warnings: [], note: "raw/imports/brain/Daily/a.md" };
    return new Response(JSON.stringify(data), { status: 200 });
  });
  return calls;
}

describe("Import notes", () => {
  it("uploads a zip, shows the plan with what is left out, and imports it", async () => {
    const calls = serve([]);
    render(<Import />);
    expect(await screen.findByText("Nothing imported yet.")).toBeTruthy();
    const input = screen.getByLabelText("Notes archive (.zip)") as HTMLInputElement;
    const file = new File(["PK"], "Brain.zip", { type: "application/zip" });
    fireEvent.change(input, { target: { files: [file] } });
    expect(await screen.findByText("Obsidian vault")).toBeTruthy();
    expect(screen.getByText("1 left out")).toBeTruthy();
    expect(screen.getByText("keys.md")).toBeTruthy();
    const up = calls.find((c) => c.url.startsWith("/api/imports/upload"))!;
    expect(up.url).toBe("/api/imports/upload?name=Brain.zip");
    expect(up.body).toBe("<file>");
    fireEvent.click(screen.getByText("Import 2 notes"));
    expect(await screen.findByText(/Imported 2 notes into raw\/imports\/brain/)).toBeTruthy();
    expect(calls.find((c) => c.url === "/api/imports" && c.method === "POST")!.body).toEqual({ upload: "u".repeat(32) });
  });

  it("ingests the next note of an import and links its conversation", async () => {
    const calls = serve([
      { batch: "brain", source: "Brain", style: "obsidian", at: "2026-12-10T10:00:00+00:00", notes: 2, done: 0, pending: 2, waiting: 0, next: ["raw/imports/brain/Daily/a.md"] },
    ]);
    const opened: string[] = [];
    render(<Import onOpenThread={(id) => opened.push(id)} />);
    expect(await screen.findByText("0 of 2 ingested · imported " + new Date("2026-12-10T10:00:00+00:00").toLocaleDateString())).toBeTruthy();
    fireEvent.click(screen.getByText("Ingest next note"));
    expect(await screen.findByText("Ingested a.md")).toBeTruthy();
    await waitFor(() => expect(calls.find((c) => c.url === "/api/imports/next")!.body).toEqual({ batch: "brain" }));
    fireEvent.click(screen.getByText("Open conversation"));
    expect(opened).toEqual(["t1"]);
  });
});
