# 6. Ship's bells

*In which Fathom rings the bell at 07:00 with a daily brief, checks the inbox every half hour, and learns to warn Marina before every spring tide.*

**You learn:** `fathom routines list`, `fathom run`, writing your own routine, schedules, `fathom serve`, Docker, and `routines.log`.

## The story

On a ship, the bell marks the watches. Marina wants the same rhythm without lifting a finger:

- a brief at 07:00 every weekday
- the inbox handled every 30 minutes during the day
- a weekly review on Friday afternoon
- a new one of her own: a **tide check** before each day's sailings

## Step 1: the built-in routines

```bash
fathom routines list
```

You get a table of every routine, with its schedule (if it has one), whether it is enabled, and its description:

| Routine | What it does |
|---|---|
| `daily-brief` | today's calendar, tasks overdue or due today, and a summary of the attention page |
| `inbox` | new email, one thread per email (see [tutorial 4](04-message-in-a-bottle.md)) |
| `weekly-review` | confirms every initiative's and platform's status with you, then a lint pass |

Run one now:

```bash
fathom run daily-brief
```

```
## Calendar
- 09:00 Galley trial run, with [[Barnaby Hake]], [[Isla Mareta]]
- 15:00 Operation Dry Socks check-in, with [[Ana Silva]], [[Rui Alves]]
## Actions
- Switch Anchor DNS 👤 [[Ana Silva]] 📅 2026-12-19 ^a-dn55 (due in 2 days)
## Attention
- 1 email not placed: [[2026-12-08-urgent-treasure]]
- 2 notes learned this week
```

## Step 2: write your own routine

A routine is a file of plain words. Create `~/.fathom/routines/tide-check.md`:

```markdown
---
description: Warn me before a spring tide floods the basement
---
Ask the corp-systems agent for today's and tomorrow's high tides in Lisbon from
the tide-api system. If any high tide is above 3.6 m, list the platforms that
still run in the basement (from the Operation Dry Socks scope) and add a task
for Rui Alves, due today, tagged #initiative/operation-dry-socks, to check the
pumps. Otherwise reply "Dry socks today."
```

It works at once, with no code and no restart:

```bash
fathom run tide-check
```

A file with the same name as a built-in one, such as `~/.fathom/routines/inbox.md`, **replaces** the built-in one.

## Step 3: give them a schedule

In `~/.fathom/config.yaml` (cron syntax: minute, hour, day, month, weekday):

```yaml
routines:
  daily-brief:   {schedule: "0 7 * * 1-5"}        # 07:00, Monday to Friday
  tide-check:    {schedule: "30 6 * * *"}         # 06:30, every day
  inbox:         {schedule: "*/30 7-19 * * 1-5"}  # every 30 min, 07:00-19:30, weekdays
  weekly-review: {schedule: "0 16 * * 5"}         # Friday 16:00
```

```mermaid
gantt
  title One weekday on the ship's bell
  dateFormat HH:mm
  axisFormat %H:%M
  todayMarker off
  section Routines
  tide-check      :06:30, 10m
  daily-brief     :07:00, 10m
  inbox (every 30 min) :07:00, 750m
  section You
  read the brief  :07:15, 15m
  answer what waits (fathom chat) :12:30, 15m
```

## Step 4: keep the bell ringing

```bash
fathom serve
```

It prints each routine and its next run time, then keeps running until Ctrl-C. Or run it in the background with Docker:

```bash
docker compose up -d
docker compose logs -f
```

Set `TZ` in `compose.yaml` (for example `TZ: Europe/Lisbon`), or 07:00 means 07:00 UTC.

Rules of the bell:

- **One routine at a time.** If two are due at once, the second waits its turn.
- **A failing routine never stops the others.**
- **A routine that waits for you isn't started again** until you answer it in `fathom chat`. The inbox is the exception: only its waiting emails wait, and the inbox goes on.
- **`docker compose stop`** waits for a running routine to finish, up to 5 minutes.

## Step 5: read the log

Every run adds one line to `~/.fathom/routines.log`:

```json
{"at": "2026-12-17T06:30:04", "routine": "tide-check", "outcome": "done", "thread": "routine-tide-check-2026-12-17", "commit": "4be1c2d..."}
{"at": "2026-12-17T07:00:02", "routine": "daily-brief", "outcome": "done", "thread": "routine-daily-brief-2026-12-17", "commit": null}
{"at": "2026-12-17T07:00:41", "routine": "inbox", "outcome": "waiting", "thread": "inbox-2026-12-17-list", "commit": "9a07e31..."}
```

The outcome is `done`, `waiting` (something waits for you) or `error`. `commit` names the vault commit the run made, if it made one: the daily brief only reads, so its commit is `null`.

## Behind the scenes

```mermaid
sequenceDiagram
  participant Bell as fathom serve
  participant TC as tide-check
  participant CS as corp-systems
  participant Tide as tide-api
  participant Vault as vault
  Bell->>TC: 06:30, run
  TC->>CS: high tides today and tomorrow?
  CS->>Tide: GET /v2/tides?port=LIS (allowed)
  Tide-->>CS: 14:32, 3.9 m
  CS-->>TC: above 3.6 m
  TC->>Vault: task for Rui: check the pumps
  Vault-->>Bell: one commit
  Bell->>Bell: routines.log: done
```

## Try it yourself

1. Write a routine called `friday-wins` that lists the tasks ticked off this week, grouped by initiative.
2. Run it with `fathom run friday-wins`.
3. Give it a Friday schedule, and leave `fathom serve` running.

Next: [who holds the wheel](07-who-holds-the-wheel.md).
