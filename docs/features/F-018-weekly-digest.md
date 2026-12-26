# F-018: Weekly "what changed" digest

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 2 |
| **Depends on** | F-004, F-006, F-011 |
| **Decisions** | — |

## Summary
A page that says what changed in the past week: tasks done, new, overdue and due soon, initiative and platform status changes, meetings, and new and most-updated pages.

## Why
Agents and routines change the vault while the owner is away. The history lists every commit, but not what they add up to. A weekly digest answers "what happened, and what needs me now?" at a glance, without a model call, so it costs nothing and cannot invent anything.

## User stories
- As the owner, I want to see on Monday morning what got done last week and what is overdue, so that I can plan the week.
- As the owner, I want to look back at any earlier week.
- As the owner, I want to keep the digest as a page, so that it is searchable and linked like the rest of the wiki.

## Behaviour
1. The digest covers `days` whole days ending on a given day (default: the last 7 days, today included). It is read from the vault's git history, like the progress dashboards; nothing new is stored and no model is called.
2. **Tasks:** done in the period (open or missing before it, done at its end), new (not there before), overdue at its end, and due in the 7 days after it; the number of tasks open.
3. **Statuses:** each initiative and platform whose `status:` differs between the start and the end of the period (before → after).
4. **Pages:** new pages (meetings listed on their own), the most-updated pages by number of commits, and removed pages. Generated pages (`actions.md`, `index.md`, `log.md`, `overview.md`, `attention.md`) and earlier digests are left out. A past week reads pages and titles as they were at its end.
5. **Changes:** the number of commits in the period, split into by Fathom, owner edits, imports and undos.
6. **Save:** the digest can be saved as `wiki/digests/<last day>.md` (`type: analysis`, tag `digest`), committed on its own as `digest: <first day> to <last day>`, after the owner's own edits.
7. **Schedule:** with `digest: {enabled: true}`, `fathom serve` saves one on its schedule (Mondays at 08:00 by default) for the whole days up to the day before, so consecutive digests leave no gap, and sends a one-line notice with counts only when `notify:` is set. A failure is logged and sends a notice too.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom digest [--days 7] [--end YYYY-MM-DD] [--save]` |
| Web UI | History (Activity) opens with **What changed**: a week at a time (← →), each task and page links to its page, **Save as a page** (`GET /api/digest?end=&days=`, `POST /api/digest`) |
| MCP | none |

## What it touches
- **Vault:** `wiki/digests/` and the `digest:` commit message ([vault format](../architecture/vault-format.md)).
- **Configuration:** `digest:` (`enabled`, `schedule`, `days`, `notify`) ([configuration](../architecture/configuration.md#weekly-digest)).
- **Agents and approvals:** none.

## Acceptance criteria
- [x] Tasks done, new, overdue and due soon, status changes, meetings and pages are reported for a week of dated commits (`tests/test_digest.py`).
- [x] An earlier week reads pages as they were at its end.
- [x] A saved digest is one commit, and is left out of the next digest.
- [x] The schedule is off by default, saves whole days up to yesterday, and notifies with counts only.

## Out of scope
- A model-written summary (the routines can do that from this page).
- Digests per initiative or per person.
