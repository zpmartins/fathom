import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BackupCard } from "../screens/settings/Backup";

const state = {
  remote: "git@github.com:me/vault.git",
  branch: "main",
  auth_env: null,
  auth_set: false,
  schedule: "0 3 * * *",
  enabled: true,
  next_run: "2026-12-11T03:00+00:00",
  history: [{ ok: false, commit: "abc", detail: "git push failed: denied", at: "2026-12-10T03:00:00+00:00" }],
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function serve() {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    calls.push({ url, method: init.method ?? "GET", body: init.body ? JSON.parse(String(init.body)) : undefined });
    const data = url.endsWith("/backup/run") ? { detail: "pushed abc to main" } : { ...state, rescheduled: true };
    return new Response(JSON.stringify(data), { status: 200 });
  });
  return calls;
}

describe("BackupCard", () => {
  it("shows the last attempt and backs up on request", async () => {
    const calls = serve();
    render(<BackupCard describe={() => "at 03:00 every day"} />);
    expect(await screen.findByText("last backup failed")).toBeTruthy();
    expect(screen.getByText("git push failed: denied")).toBeTruthy();
    fireEvent.click(screen.getByText("Back up now"));
    expect(await screen.findByText("Backup done: pushed abc to main.")).toBeTruthy();
    expect(calls.some((c) => c.url === "/api/backup/run" && c.method === "POST")).toBe(true);
  });

  it("asks for a token secret only for an https remote, and keeps unsaved edits", async () => {
    const calls = serve();
    render(<BackupCard describe={() => null} />);
    const remote = (await screen.findByDisplayValue(state.remote)) as HTMLInputElement;
    expect(screen.queryByText("Token secret (HTTPS)")).toBeNull();
    fireEvent.change(remote, { target: { value: "https://github.com/me/vault.git" } });
    expect(screen.getByText("Token secret (HTTPS)")).toBeTruthy();
    // with unsaved edits, Back up now and the on/off switch wait for Save
    expect((screen.getByText("Back up now") as HTMLButtonElement).disabled).toBe(true);
    expect((document.querySelector(".switch input") as HTMLInputElement).disabled).toBe(true);
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.url).toBe("/api/settings/backup");
    expect(put.body).toMatchObject({ remote: "https://github.com/me/vault.git", branch: "main", auth_env: null });
  });
});
