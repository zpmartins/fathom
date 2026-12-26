import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Interrupt } from "../api";
import { announce, notice, pendingKey } from "../notify";

const item = (over: Partial<Interrupt>): Interrupt =>
  ({ thread_id: "routine-daily-brief-1", id: "i1", kind: "approval", ...over }) as Interrupt;

class FakeNotification {
  static permission: NotificationPermission = "granted";
  static shown: { title: string; body?: string }[] = [];
  onclick: (() => void) | null = null;
  constructor(title: string, opts?: NotificationOptions) {
    FakeNotification.shown.push({ title, body: opts?.body });
  }
  close() {}
}

beforeEach(() => {
  localStorage.clear();
  FakeNotification.shown = [];
  vi.stubGlobal("Notification", FakeNotification);
});
afterEach(() => vi.unstubAllGlobals());

const hidden = (v: boolean) => Object.defineProperty(document, "hidden", { value: v, configurable: true });

describe("notify", () => {
  it("names the kind and the thread, never content", () => {
    expect(notice([item({ kind: "question" })])).toBe("A question is waiting for you (routine-daily-brief-1).");
    expect(notice([item({}), item({ id: "i2" })])).toBe("2 things are waiting for you.");
    expect(pendingKey(item({}))).toBe("routine-daily-brief-1:i1");
  });

  it("shows a notification only when on and the tab is in the background", () => {
    hidden(true);
    announce([item({})], () => undefined);
    expect(FakeNotification.shown).toHaveLength(0); // not turned on
    localStorage.setItem("fathom-notify", "on");
    hidden(false);
    announce([item({})], () => undefined);
    expect(FakeNotification.shown).toHaveLength(0); // tab in front
    hidden(true);
    announce([], () => undefined);
    announce([item({})], () => undefined);
    expect(FakeNotification.shown).toEqual([{ title: "Fathom", body: "An approval is waiting for you (routine-daily-brief-1)." }]);
  });
});
