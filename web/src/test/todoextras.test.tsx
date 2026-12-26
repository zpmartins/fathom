import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Actions } from "../screens/Actions";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const item = (id: string, text: string, extra: object = {}) => ({
  id,
  text,
  done: false,
  owner: "Ana",
  due: "2026-12-10",
  path: "wiki/meetings/s.md",
  line: 1,
  initiatives: [],
  platforms: [],
  flags: [],
  duplicate: false,
  priority: null,
  recur: null,
  snooze: null,
  snoozed: false,
  ...extra,
});

const data = {
  today: "2026-12-10",
  hand_edited: false,
  items: [
    item("aaaa", "Weekly report", { priority: "high", recur: "every week" }),
    item("bbbb", "Later thing", { snooze: "2026-12-14", snoozed: true }),
  ],
};

describe("To-dos priority, snooze and repeat", () => {
  it("shows the signs, hides snoozed items and changes them", async () => {
    const calls: { url: string; method: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      const method = init.method ?? "GET";
      calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined });
      return new Response(JSON.stringify(method === "PATCH" ? { warnings: [] } : data), { status: 200 });
    });
    render(<Actions onOpenPage={() => {}} />);
    expect(await screen.findByText("Weekly report")).toBeTruthy();
    expect(screen.getByTitle("high priority")).toBeTruthy();
    expect(screen.getByText("🔁 every week")).toBeTruthy();
    expect(screen.queryByText("Later thing")).toBeNull();

    fireEvent.click(screen.getByText("Snooze, priority, repeat"));
    fireEvent.change(screen.getByLabelText("Snooze"), { target: { value: "2026-12-11" } });
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")).toMatchObject({ url: "/api/actions/aaaa", body: { snooze: "2026-12-11" } });
    fireEvent.change(screen.getByLabelText("Priority"), { target: { value: "" } });
    await waitFor(() => expect(calls.filter((c) => c.method === "PATCH")[1]?.body).toEqual({ priority: null }));

    fireEvent.click(screen.getByText("Snoozed (1)"));
    expect(await screen.findByText("Later thing")).toBeTruthy();
    expect(screen.getByText("⏳ until 2026-12-14")).toBeTruthy();
  });
});
