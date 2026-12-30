// Browser notifications when something new waits for you (an approval, a
// question or a note to check), while the Fathom tab is in the background.
// Turned on in Settings → Appearance; kept in this browser's localStorage.

import { useSyncExternalStore } from "react";
import type { Interrupt } from "./api";

const KEY = "fathom-notify";
const listeners = new Set<() => void>();

export function notifySupported(): boolean {
  return typeof window !== "undefined" && "Notification" in window;
}

export function permission(): NotificationPermission | "unsupported" {
  return notifySupported() ? Notification.permission : "unsupported";
}

export function notifyOn(): boolean {
  return localStorage.getItem(KEY) === "on" && permission() === "granted";
}

function changed(): void {
  listeners.forEach((l) => l());
}

// Turn notifications on (asking the browser first) or off.
export async function setNotify(on: boolean): Promise<void> {
  if (on && notifySupported() && Notification.permission === "default") {
    await Notification.requestPermission();
  }
  if (on && permission() === "granted") localStorage.setItem(KEY, "on");
  else localStorage.removeItem(KEY);
  changed();
}

// "on", "off", "blocked" (the browser refused) or "unsupported".
export type NotifyState = "on" | "off" | "blocked" | "unsupported";

function state(): NotifyState {
  const p = permission();
  if (p === "unsupported") return "unsupported";
  if (p === "denied") return "blocked";
  return notifyOn() ? "on" : "off";
}

// Re-read when the permission changes in the browser's site settings.
let watching = false;
function watchPermission(): void {
  if (watching || !navigator.permissions) return;
  watching = true;
  navigator.permissions
    .query({ name: "notifications" })
    .then((status) => {
      status.onchange = changed;
    })
    .catch(() => {
      /* not supported: the state is read again on the next render */
    });
}

export function useNotify(): NotifyState {
  return useSyncExternalStore((l) => {
    listeners.add(l);
    watchPermission();
    return () => listeners.delete(l);
  }, state);
}

export const pendingKey = (p: Interrupt): string => `${p.thread_id}:${p.id ?? ""}`;

// The text for the items that are new since the last check. Names only: the
// notification shows on the lock screen, so no page content goes in it.
export function notice(fresh: Interrupt[]): string {
  if (fresh.length === 1) {
    const p = fresh[0];
    const what = p.kind === "question" ? "A question" : p.kind === "note" ? "A note to check" : p.kind === "limit" ? "A token limit" : "An approval";
    return `${what} is waiting for you (${p.thread_id}).`;
  }
  return `${fresh.length} things are waiting for you.`;
}

// Show a notification for the new items, if they are on and the tab is hidden.
export function announce(fresh: Interrupt[], onClick: () => void): void {
  if (fresh.length === 0 || !notifyOn() || !document.hidden) return;
  try {
    const n = new Notification("Fathom", { body: notice(fresh), tag: "fathom-pending" });
    n.onclick = () => {
      window.focus();
      onClick();
      n.close();
    };
  } catch {
    // Android Chrome allows notifications only from a service worker; the
    // badge in the top bar still shows what waits.
  }
}

// A notice that a meeting is about to start, once per event (kept for the
// day in sessionStorage). Names only the time: it shows on the lock screen.
export function meetingSoon(key: string, start: string, minutes: number): void {
  if (!notifyOn()) return;
  const seen = `fathom-prep:${key}`;
  if (sessionStorage.getItem(seen)) return;
  sessionStorage.setItem(seen, "1");
  try {
    const when = minutes <= 0 ? "now" : `in ${minutes} min`;
    const n = new Notification("Fathom", {
      body: `A meeting starts ${when} (${start}). Its prep is on Today.`,
      tag: `fathom-prep-${key}`,
    });
    n.onclick = () => {
      window.focus();
      n.close();
    };
  } catch {
    // Android Chrome allows notifications only from a service worker.
  }
}
