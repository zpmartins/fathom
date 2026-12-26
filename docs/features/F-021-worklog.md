# F-021: Worklog

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 2 |
| **Depends on** | F-001, F-005, F-006, F-011, F-012 |
| **Decisions** | — |

## Summary
A day-by-day record of what the owner worked on. Part of it writes itself from what Fathom already keeps (pages edited, chats, quick captures, to-dos ticked off, meetings, received files, imports, undos and approval answers). The rest is lines the owner types in plain words, such as "I have been checking this topic with Ana of the project billing in the scope of the initiative Atlas": the people, platforms ("projects") and initiatives they name become links to their pages, with no model call. The web UI shows the log as a day or a week, filterable by person, platform and initiative, and each person, initiative and platform page shows its own part of it.

## Why
At the end of a week it is hard to say what went where: which topics took the time, who was involved, which initiatives moved. Fathom already sees much of the work as it happens, and the rest (a call, a hallway chat, an hour on a spreadsheet) takes one line to note if it costs no more than that. Linking each line to the pages it is about lets the log answer "what have I done with Ana this month?" or "what went into Atlas this week?" without a report.

## User stories
- As the owner, I write "checked the cutover with Priya of the project Tidepool for 45m" and it is kept for today, with Priya and Tidepool linked.
- As the owner, I note something from yesterday or Monday ("yesterday at 16:00 …", "on monday …").
- As the owner, I see my week as a timeline: my own lines and what I did in Fathom, with the time I noted per day.
- As the owner, I filter the log by a person, a platform or an initiative, and see the same on their pages.
- As the owner, I add a line from anywhere: the quick capture box (press `C`), a terminal or an MCP client.

## Behaviour
1. **Writing a line.** A typed line goes on its day's page, `wiki/worklog/<YYYY-MM-DD>.md` (`type: worklog`), under `## Entries`, in time order, as `- HH:MM <text> ⏱ <time spent> ^w-<id>`, in its own commit (`worklog: <first words> (<web|cli|mcp:…>)`). The owner's own uncommitted edits are committed first as `owner edits`. No model is called.
2. **When and how long.** `yesterday`, `today`, `on monday` (the last Monday, today if it is one), `last friday` (the Friday before today), `on 2026-12-09` or a date at the start set the day; `at 14:30` or a time at the start (`09:05 …`) sets the time; `for 45m`, `for 1h30`, `for 2 hours`, `(30m)` set the time spent. These words are taken out of the text. A day in the future is refused. A line for today with no time gets the current time; a line for another day with no time has none and sorts at the end of its day.
3. **Names become links.** Person, initiative, platform and community ([F-023](F-023-communities.md)) pages are matched by title, alias or file name, longest name first, accents and case ignored. A single word in lower case matches only right after a word that says its kind ("the project billing"), so ordinary words stay words. A first name matches when one person alone has it. When a name could be an initiative and a platform, the word before it decides: `with`/`and`/`met`/`called`/`asked`/`told` mean a person, `project`/`platform`/`ship`/`system` a platform, `initiative`/`goal`/`expedition`/`programme` an initiative, `guild`/`community`/`group`/`forum`/`chapter`/`cop` a community (the naming styles' words). `@Name` and `@"Full Name"` always mean a person; `[[links]]` already typed are kept. People are linked by name (`[[Ana Silva|Ana]]`), initiatives and platforms by file name (`[[billing]]`), as the vault writes them. A capitalised name after one of those words that matches no page is kept as text and reported ("no platform page called 'Zephyr'"); no page is created.
4. **Activity entries** are read back on each view, never stored:
   - the vault's commits: the owner's page edits (`owner edits`, `owner edit: …`), chat turns (`fathom: <request>`), quick captures, to-dos ticked off or changed, meeting captures, received files, imports, undos, and any other commit that changed wiki pages;
   - the owner's answers to approvals (`approved`, `edited`, `rejected` in `<home>/audit.jsonl`; what the policy allowed or denied by itself is left out);
   - the chat turns the owner started, from `<home>/turns.jsonl`: each finished turn (the web UI, the CLI, a button that starts a turn) adds a line with its time, thread, the request's first 300 characters (secret values masked), how it ended and its commit (file mode 0600). A turn and its commit become one entry; the commit after an answer the same day joins it. Threads Fathom starts by itself (`routine-…`, `agenda-…`, `inbox-…`) are left out.
   - `worklog:`, `digest:` and `vault: init` commits, and generated pages, are left out.
5. **What an entry is about.** A written line: the pages it links. A commit: the person, initiative and platform pages it changed, and the people, attendees, initiatives and platforms named in the frontmatter of the other pages it changed (a meeting's attendees, a received file's initiatives and sender). A to-do: its owner, its tags and its page. A chat turn, a capture or an approval: the names in its text, matched as in 3.
6. **The timeline.** A day or a week (Monday to Sunday), oldest first, with per-day counts and time spent. Filters by person, platform and initiative combine (all must match). "My lines" shows the written lines only, "Fathom activity" the rest. At most 62 days at a time.
7. **Removing a line** takes it off its day page in a commit (`worklog: removed an entry of <day>`); editing a line is done on the day page.

## Interfaces
| Interface | What the user does |
|---|---|
| Web UI | **Worklog** (Work log, Captain's log): the line box with a live preview of the day, time and links; Day / Week, ‹ This week ›, the week strip (click a day), Person / platform / initiative filters, Everything / My lines / Fathom activity; each entry's links open the page, **open chat** opens its thread, **remove** takes a written line off. People, and an initiative's or platform's dashboard: a **Worklog** card with the last 30 days and **Open worklog** with that filter. Quick capture (`C`): a third tab, **Worklog**, or a line starting `log:` |
| API | `GET /api/worklog?start=&end=` (or `days=`) `&person=&initiative=&platform=&community=&show=all\|written\|activity`, `GET /api/worklog/pages`, `POST /api/worklog/preview` (nothing written), `POST /api/worklog`, `DELETE /api/worklog/{day}/{id}`; `POST /api/capture` with `kind: "log"` or a `log:` line |
| CLI | `fathom log "text"`; `fathom capture --log "text"` (or `log: …`); `fathom worklog [--day YYYY-MM-DD] [--week] [--person NAME] [--platform NAME] [--initiative NAME] [--community NAME] [--written]` |
| MCP | the `capture` tool with `kind: "log"`, or text starting `log:` (group `capture`) |
| Agents | none: worklog pages are ordinary wiki pages they can read |

## What it touches
- **Vault:** `wiki/worklog/<day>.md` pages (`type: worklog`), see the [vault format](../architecture/vault-format.md). Their links are graph edges, so a person's page lists the days that mention them under "Mentioned in". Lint does not call day pages orphans.
- **Fathom home:** `turns.jsonl` (new, 0600), read with `audit.jsonl`.
- **Session:** `FathomSession.send` and `resume` note each turn in `turns.jsonl`; a failure to write it never fails the turn.
- **Quick capture** ([F-011](F-011-web-ui.md)) and the MCP `capture` tool ([F-012](F-012-mcp-server.md)) take a third kind, `log`.
- **Demo:** `fathom demo` writes six lines over the week.

## Acceptance criteria
- [x] A typed line lands on its day page in time order, with names linked, its day, time and time spent read from the words, in one commit (`tests/test_worklog.py`).
- [x] Ordinary words, shared first names and lower-case single words without a kind word are not linked; unknown names after a kind word are reported.
- [x] Activity entries come from commits, chat turns and owner approval answers; a turn and its commits are one entry; automatic threads and the worklog's own commits are left out.
- [x] Entries filter by person, initiative and platform, from the web API and the CLI.
- [x] The web UI shows the day and week timeline, the filters, the cards on people, initiative and platform pages, and quick capture writes a line (`web/src/test/worklog.test.tsx`).
- [x] The MCP `capture` tool writes a line with `kind: "log"`.

## Known limits
- Chat turns from before this version are known only by their commits ("Asked Fathom: <the commit message>"), and a question that changed nothing left no commit, so it is not in the log.
- A Fathom command that commits without a turn (`fathom ingest`, a routine run before this version) shows as its commit subject.
- Names are matched against people, initiative, platform and community pages only; other pages are linked only when typed as `[[links]]`.
- Time spent is what the owner writes; activity entries have none.

## Out of scope
- Timesheets or exports to a time-tracking tool (a plugin could read the day pages).
- Logging from the calendar (meetings attended are in Meetings and the activity entries when notes are taken).
