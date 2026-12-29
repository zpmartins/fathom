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

function serve(imports: unknown[], repeats: unknown[] = [], result: object = {}) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    const body = init.body instanceof Blob ? "<file>" : init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body });
    let data: unknown = { imports };
    if (url.startsWith("/api/imports/upload")) data = { upload: "u".repeat(32), plan, repeats };
    else if (url === "/api/imports" && method === "POST") data = { batch: "brain", mode: "new", notes: 2, path: "raw/imports/brain", commit: "abc", to_ingest: 2, counts: {}, ...result };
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

  const zero = { new: 0, changed: 0, same: 0, yours: 0, both: 0, deleted: 0, removed: 0 };
  const repeat = {
    batch: "brain-2",
    source: "Brain",
    at: "2026-12-10T10:00:00+00:00",
    match: "name",
    merge: { ...zero, new: 1, changed: 2, both: 1, yours: 1 },
    replace: { ...zero, new: 1, changed: 3, yours: 2, removed: 1, removed_sample: ["old.md"] },
  };

  async function chooseFile() {
    const file = new File(["PK"], "Brain.zip", { type: "application/zip" });
    fireEvent.change(await screen.findByLabelText("Notes archive (.zip)"), { target: { files: [file] } });
    await screen.findByText(/You imported this before/);
  }

  it("asks what to do with an archive that was imported before", async () => {
    const calls = serve([], [repeat], { mode: "replace", counts: { ...zero, new: 1, changed: 3, removed: 1 } });
    render(<Import />);
    await chooseFile();
    // nothing is chosen for you
    expect((screen.getByText("Import 2 notes") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/adds 1 new file, updates 2 that changed, keeps both versions of 1 you also edited\. 1 file you edited or deleted stays as you left it\. Nothing is removed\./)).toBeTruthy();
    expect(screen.getByText(/1 new, 3 changed, 1 removed\. Your edits to 2 files are dropped\./)).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: /^Replace/ }));
    expect(screen.getByText("1 file will be removed")).toBeTruthy();
    expect(screen.getByText("old.md")).toBeTruthy();
    fireEvent.click(screen.getByText("Replace with 2 notes"));
    expect(await screen.findByText(/Replaced raw\/imports\/brain: 1 new, 3 changed, 1 removed\./)).toBeTruthy();
    expect(calls.find((c) => c.url === "/api/imports" && c.method === "POST")!.body).toEqual({
      upload: "u".repeat(32), mode: "replace", into: "brain-2",
    });
  });

  it("merges into the earlier import you pick, and a duplicate names none", async () => {
    const calls = serve([], [repeat, { ...repeat, batch: "brain", match: "content", merge: zero }], { mode: "merge", commit: null, counts: zero });
    render(<Import />);
    await chooseFile();
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "brain" } });
    expect(screen.getByText(/another name but mostly the same notes/)).toBeTruthy();
    expect(screen.getByText(/Nothing new to add\./)).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: /^Merge/ }));
    fireEvent.click(screen.getByText("Merge 2 notes"));
    expect(await screen.findByText(/is up to date/)).toBeTruthy();
    const posts = () => calls.filter((c) => c.url === "/api/imports" && c.method === "POST").map((c) => c.body);
    expect(posts()).toEqual([{ upload: "u".repeat(32), mode: "merge", into: "brain" }]);
    await chooseFile();
    fireEvent.click(screen.getByRole("radio", { name: /^Duplicate/ }));
    fireEvent.click(screen.getByText("Duplicate 2 notes"));
    await waitFor(() => expect(posts()[1]).toEqual({ upload: "u".repeat(32), mode: "duplicate" }));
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
