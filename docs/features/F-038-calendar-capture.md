# F-038: Calendar capture from email

| | |
|---|---|
| **Status** | Shipped (live check open) |
| **Phase** | 4 (real use) |
| **Depends on** | F-037 (capture from email), F-040 (typed tags), F-039 (review queue) |
| **Decisions** | None |

## Summary
Mail yourself `[fathom event] Lunch with Ana friday 12:30 for 1h` (or `[fathom meeting] …`, or `[fathom] event: …`) and Fathom puts the event in **Waiting for you** with its day and time. **Add to calendar** creates it in your own calendar; **Reject** drops it. Nothing reaches the calendar before you press the button.

## Why
Plans made on the phone ("lunch Friday?") belong in the calendar, but opening the calendar app, picking the day and typing the title is the step that gets skipped. A mail to yourself is already the habit for to-dos (F-037).

## User stories
- As the owner, I mail `[fathom event] Budget call tomorrow at 9` and later press **Add to calendar** on the laptop.
- As the owner, I see the day and time Fathom read before anything is created, and fix the text if it read it wrong.

## Behaviour

```mermaid
flowchart LR
  m["[fathom event] Lunch with Ana friday 12:30 for 1h<br/>from a safe sender"] --> w["Waiting for you<br/>Event · Fri 2026-12-25 12:30–13:30"]
  w -- "Add to calendar" --> c["create-calendar-event<br/>(calendar MCP server)"]
  w -- Reject --> x["Dropped"]
  w -- Edit --> w
```

1. **Which mails.** A captured mail (safe sender, tag) whose kind is event: the typed tags `[fathom event]` and `[fathom meeting]`, or the text starting `event:` after the plain tag. `typed_tags` in Settings lists `[fathom event]` beside the others.
2. **What is read** (no model): the day (`today`, `tomorrow`, `friday`, `next tue`, `2026-12-22`, `22/12`; with none, the day the mail arrived), the start time (`12:30`, `14.00`, `at 9`, `3pm`), the length (`for 45m`, `for 1h`, `for 1.5h`; 30 minutes when not said, 5 minutes to 12 hours), and the rest is the title. "Tomorrow" counts from when the mail arrived; a day word said on that weekday is next week's, as for to-dos.
3. **Always waits.** Creating an event writes outside the vault, so every event waits in Waiting for you → Captures from email, even with **Review captures first** off. The card shows the title and when; **Add to calendar** creates it, **Edit** changes the text first, **Reject** drops it.
4. **Refused with the reason**, and the card keeps waiting: no start time (*say when it starts*; all-day events are not supported), a time already gone when you press the button, a calendar that answers with an error, or the create tool set to Block.
5. **Your calendar only.** Nobody is invited and nothing else is changed.
6. **Any calendar** ([ADR-0018](../decisions/0018-platform-independent-connections.md)): the **Calendar** connection (`mail_capture.calendar`) names any MCP server in `mcp.json` and its tool that creates an event, with argument templates (`{subject}`, `{start}`/`{end}` local, `{start_utc}`/`{end_utc}`, `{start_iso}`/`{end_iso}` with the offset, `{minutes}`). The mail server and the calendar server can be different ones. With none set, events wait and say how to connect one.
7. **Dummy mode**: events go to `<home>/dummy-calendar.json`.

## Interfaces
| Interface | What the user does |
|---|---|
| Mail | `[fathom event] …`, `[fathom meeting] …`, `[fathom] event: …` |
| Web UI | Waiting for you → Captures from email: an **Event** card with **Add to calendar**, Edit, Reject; Settings → Integrations → Capture from email shows the event example |
| CLI | `fathom capture-mail review` shows the event's time; `--accept ID` adds it |
| Config | `mail_capture.calendar: {server, tool, args}` ([configuration](../architecture/configuration.md)) |

## What it touches
- **Code:** new `core/mail_events.py` (parsing, the target tool, the dummy calendar); `core/mail_capture.py` (the `event` kind always queues), `core/capture_review.py` (preview and Add to calendar), `core/config.py` (`MailCalendarCfg`), `core/connections.py` (the `calendar` job).
- **Vault:** nothing; the event is in the calendar, and the accepted card's result says where.

## Acceptance criteria
- [x] Day, time, length and title are read from the text; vague or past events are refused with the reason (`tests/test_mail_events.py`).
- [x] An event waits even with review off; Add to calendar calls the connected create tool with filled arguments.
- [x] A blocked tool, a calendar error or a missing calendar leave it waiting with the reason.
- [x] Dummy mode adds to the dummy calendar.
- [x] The Event card and its button (`capturereview.test.tsx`).
- [ ] Checked live against the owner's calendar server (no live tests yet).

## Known limits
- No all-day events, no invitees, no location, no recurring events.
- The create tool's own setting in Settings → MCP servers does not matter except **Block**: your press of Add to calendar is the approval.
