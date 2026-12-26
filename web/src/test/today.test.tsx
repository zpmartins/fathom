import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Today } from "../screens/Today";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

const ev = (id: string, title: string, start: string, extra: object = {}) => ({
  id,
  title,
  start,
  end: "",
  attendees: ["Ana Silva", "Bob"],
  location: "",
  join_url: "",
  people: [
    { name: "Ana Silva", page: "ana-silva" },
    { name: "Bob", page: null },
  ],
  capture: null,
  ...extra,
});

const data = {
  date: "2026-12-10",
  agenda: {
    day: "2026-12-10",
    fetched_at: "2026-12-10T07:00:03",
    source: "calendar",
    events: [
      ev("e1", "Atlas sync", "00:00", { capture: { id: "2026-12-10-atlas-sync.capture", status: "sealed", page: null } }),
      ev("e2", "Planning", "23:59", { join_url: "https://meet.example.com/x" }),
    ],
  },
  due: [
    { id: "aaaa", text: "Late thing", owner: "Ana", due: "2026-12-08", path: "wiki/meetings/s.md", overdue: true, flags: ["overdue"] },
    { id: "bbbb", text: "Today thing", owner: null, due: "2026-12-10", path: "wiki/meetings/s.md", overdue: false, flags: ["no owner"] },
  ],
  to_finish: [{ id: "2026-12-10-atlas-sync.capture", title: "Atlas sync", date: "2026-12-10", status: "sealed" }],
  brief: { thread_id: "routine-daily-brief-2026-12-10", text: "## Calendar\n- 09:00 Atlas sync", waiting: false },
  inbox_notes: [],
  prep_minutes: null as number | null,
};

const prepData = {
  event: { id: "e2", title: "Planning", start: "23:59", end: "", attendees: ["Ana Silva"] },
  people: [{ name: "Ana Silva", page: "wiki/people/ana-silva.md", role: "CTO", org: "Acme Ltd" }],
  todos: [{ id: "cccc", text: "Send the plan", owner: "Ana", due: "2026-12-08", overdue: true, path: "wiki/m.md" }],
  meetings: [{ title: "Atlas steering", date: "2026-12-04", page: "wiki/meetings/a.md", summary: "Cutover slips.", shared: ["ana-silva"] }],
  goals: [{ stem: "atlas", title: "Project Atlas", page: "wiki/initiatives/atlas.md", status: "amber", reason: "Waiting on sign-off" }],
};

function serve() {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined });
    let out: unknown = data;
    if (url.startsWith("/api/today/prep/")) out = prepData;
    else if (url === "/api/meetings") out = { id: "2026-12-10-planning.capture" };
    else if (url.startsWith("/api/actions/")) out = { warnings: [] };
    return new Response(JSON.stringify(out), { status: 200 });
  });
  return calls;
}

describe("Today", () => {
  it("shows the day, starts notes from an event, ticks a to-do and opens the brief", async () => {
    const calls = serve();
    const meetings: string[] = [];
    const pages: string[] = [];
    const threads: string[] = [];
    render(
      <Today
        pending={[{ thread_id: "t", id: "i", kind: "approval", payload: {} }]}
        onOpenPage={(p) => pages.push(p)}
        onOpenMeeting={(id) => meetings.push(id)}
        onOpenThread={(id) => threads.push(id)}
        onOpenWaiting={() => {}}
        onOpenTasks={() => {}}
        onChanged={() => {}}
      />,
    );
    expect(await screen.findByText("Planning")).toBeTruthy();
    expect(screen.getByText("1 approval")).toBeTruthy();
    expect(screen.getByText("Join").getAttribute("href")).toBe("https://meet.example.com/x");
    expect(screen.getByText("next")).toBeTruthy(); // Planning, at 23:59, is still ahead

    fireEvent.click(screen.getAllByText("Ana Silva")[0]);
    expect(pages).toEqual(["wiki/people/ana-silva.md"]);

    fireEvent.click(screen.getByText("Finish notes"));
    expect(meetings).toEqual(["2026-12-10-atlas-sync.capture"]);

    fireEvent.click(screen.getByText("Start notes"));
    await waitFor(() => expect(meetings).toEqual(["2026-12-10-atlas-sync.capture", "2026-12-10-planning.capture"]));
    expect(calls.find((c) => c.url === "/api/meetings")!.body).toEqual({
      title: "Planning",
      attendees: ["Ana Silva", "Bob"],
      event_id: "e2",
    });

    fireEvent.click(screen.getByLabelText("Done: Late thing"));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/actions/aaaa" && c.method === "POST")).toBe(true));

    fireEvent.click(screen.getByText("Show"));
    expect(await screen.findByText("09:00 Atlas sync")).toBeTruthy();
    fireEvent.click(screen.getByText(/^Open in/));
    expect(threads).toEqual(["routine-daily-brief-2026-12-10"]);
  });

  it("says when there is no calendar yet", async () => {
    vi.stubGlobal("fetch", async () =>
      new Response(JSON.stringify({ ...data, agenda: null, due: [], to_finish: [], brief: null }), { status: 200 }),
    );
    render(
      <Today pending={[]} onOpenPage={() => {}} onOpenMeeting={() => {}} onOpenThread={() => {}}
        onOpenWaiting={() => {}} onOpenTasks={() => {}} onChanged={() => {}} />,
    );
    expect(await screen.findByText(/No calendar for today yet/)).toBeTruthy();
    expect(screen.getByText("Nothing waits for you.")).toBeTruthy();
    expect(screen.getByText("The daily brief has not run today.")).toBeTruthy();
  });

  it("shows a meeting's prep on request", async () => {
    const calls = serve();
    const pages: string[] = [];
    render(
      <Today pending={[]} onOpenPage={(p) => pages.push(p)} onOpenMeeting={() => {}} onOpenThread={() => {}}
        onOpenWaiting={() => {}} onOpenTasks={() => {}} onChanged={() => {}} />,
    );
    await screen.findByText("Planning");
    expect(screen.queryByLabelText("Meeting prep")).toBeNull();
    const buttons = screen.getAllByText("Prep");
    fireEvent.click(buttons[1]);
    expect(await screen.findByText("Send the plan")).toBeTruthy();
    expect(calls.some((c) => c.url === "/api/today/prep/e2")).toBe(true);
    expect(screen.getByText(/CTO, Acme Ltd/)).toBeTruthy();
    expect(screen.getByText("Cutover slips.")).toBeTruthy();
    fireEvent.click(screen.getByText("Project Atlas"));
    expect(pages).toEqual(["wiki/initiatives/atlas.md"]);
    fireEvent.click(buttons[1]);
    expect(screen.queryByLabelText("Meeting prep")).toBeNull();
  });

  it("opens the prep by itself when the next meeting is close", async () => {
    vi.stubGlobal("fetch", async (url: string) =>
      new Response(JSON.stringify(url.startsWith("/api/today/prep/") ? prepData : { ...data, prep_minutes: 1440 }), {
        status: 200,
      }),
    );
    render(
      <Today pending={[]} onOpenPage={() => {}} onOpenMeeting={() => {}} onOpenThread={() => {}}
        onOpenWaiting={() => {}} onOpenTasks={() => {}} onChanged={() => {}} />,
    );
    expect(await screen.findByText("Send the plan")).toBeTruthy();
    expect(screen.getByText(/^in \d+ min$/)).toBeTruthy();
  });
});
