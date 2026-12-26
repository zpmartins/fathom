# F-036: Offline capture on the phone

| | |
|---|---|
| **Status** | Withdrawn on 2026-12-18: Fathom answers only the computer it runs on ([ADR-0017](../decisions/0017-local-only-web-server.md)); capture away from the desk is [F-037](F-037-mail-capture.md), by email |
| **Phase** | 4 (real use) |
| **Depends on** | F-011 (the installable app), F-018 (quick capture), F-021 (worklog) |
| **Decisions** | None |

## Withdrawn
Shipped in 0.1.0, removed in the next release. Fathom is a local application, and its web service now accepts requests only from the computer it runs on. The outbox, its bar and the caching service worker are gone; `/sw.js` now only clears and unregisters the worker 0.1.0 installed, and `/api/capture` no longer takes `at` and `client_id`. The rest of this page records what 0.1.0 did.

## Summary (as shipped in 0.1.0)
The installed app opens on the phone with no connection, and **Capture** keeps a to-do, note or worklog line on the phone when Fathom can't be reached (no signal, the computer asleep or Fathom stopped). It is sent on its own when Fathom answers again, with the time it was written, so "tomorrow" means what it meant then. Nothing else is stored on the phone.

## Why
Capture is most useful away from the desk: in a corridor, on a train, after a meeting in another building. Before this, a capture with no connection failed and was lost.

## Behaviour

```mermaid
sequenceDiagram
  participant You
  participant Phone as Phone (Fathom app)
  participant Fathom as Fathom on your computer
  You->>Phone: Capture "Ask Ana @Ana tomorrow"
  Phone--xFathom: no answer
  Phone->>Phone: keep it (time written, id)
  Note over Phone: "1 capture kept on this device"
  Phone->>Fathom: connection back: send it (time, id)
  Fathom->>Fathom: "tomorrow" from the time written
  Fathom-->>Phone: saved
  Phone->>Phone: forget it
```

- **The app opens offline.** A service worker (`/sw.js`) keeps the app itself: its page, built scripts and styles, manifest and icons. It never stores or answers anything under `/api/`, so your data stays on the computer. Browsers allow it only over https or on localhost, which the [Tailscale setup](../guide/getting-started.md#use-it-from-your-phone) gives.
- **Kept, not lost.** When a to-do, note or worklog capture gets no answer (no connection, or 502/503/504 from the private-network proxy), it is kept in the browser's storage with the time it was written and an id. Capture says "Kept on this device, sent when Fathom can be reached". A web page is not kept: saving it needs Fathom to fetch the page.
- **Sent later, in order.** A bar under the header shows how many captures wait, with **Send now**. They are sent when the connection comes back, when the app is opened again, and every 30 seconds while any wait. Each send carries `at` (when it was written) and `client_id`.
- **Saved once.** `POST /api/capture` remembers the last 500 `client_id`s and answers a resend with the first answer, so a capture whose answer got lost is not saved twice (this memory does not survive a restart of `fathom serve`).
- **Time.** `at` is converted to the computer's local time; a time ahead of the computer's clock counts as now.
- **Refused.** A capture Fathom refuses (for example too long) stays in the bar with the reason until you **Discard** it.
- Screens other than Capture say "Fathom can't be reached right now (no connection, or the computer is asleep). Capture still works: it is kept on this device." instead of a raw network error.

## Out of scope
Reading the wiki offline; saving web pages, meetings or chat offline; background sync while the app is closed (browsers on iPhone do not offer it).

## Tests
Removed with the feature. `tests/test_web.py` checks that `/sw.js` (now the clean-up worker) is served with `no-cache`; `tests/test_local_only.py` covers what replaced it.
