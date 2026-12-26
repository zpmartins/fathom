# F-004: Action items (attention list)

| | |
|---|---|
| **Status** | In progress |
| **Phase** | 1 |
| **Depends on** | F-001 |

## Summary
One consolidated, always-current list of what needs attention: who owns each item, when it's due, which initiative, platform or community it belongs to, and where it came from.

## Why
Action items are scattered across meetings, emails, initiatives and platforms, and that is how they get lost.

## User stories
- As the owner, I see everything that's due this week, grouped by initiative or platform.
- As the owner, I tick an item off in any view, and the page it came from is updated too.
- As the owner, I'm told about items that are overdue, have no owner, or have no date.

## Behaviour
- Items live **in their source page** as task lines (see [vault format](../architecture/vault-format.md#action-item-line)), each with a stable `^a-<id>`.
- The `actions` agent:
  - regenerates `wiki/actions.md`, grouped by initiative, then platform, then community (tasks with only a `#community/<slug>` tag, [F-023](F-023-communities.md)), then due date and owner (tasks with no tag go last), with links back to each source line
  - flags items that are overdue, have no owner, have no date, or are duplicates
  - proposes closing items that a newer source shows are done
- Status changes always edit the source line. `actions.md` is only ever regenerated.
- **Priority, repeat and snooze** (signs after the due date, see [vault format](../architecture/vault-format.md#action-item-line)): set from To-dos (**Snooze, priority, repeat** under an item), `PATCH /api/actions/{id}` (`priority`, `snooze`, `recur`; null clears), `fathom actions priority|snooze|repeat`, or typed in a quick capture (`!` or `!!` high, `!medium`, `!low`, `every week`). Only those signs on the line change. Snoozed items have their own view, Snoozed.
- **Waiting on others** (`core/waiting_on.py`, no model call): once `me:` in `config.yaml` names you (names, aliases, emails or your person page's name), every open item owned by someone else is something you wait on. They are grouped by person (matched to people pages, so `[[Ana]]` and `[[Ana Silva]]` are one person), people with the most overdue items first, each item with the date of the page it came from ("asked 2026-11-02"). Each person has a ready-made **nudge** (a short follow-up listing up to five items) to copy into a chat or an email; Fathom sends nothing. `fathom demo` sets `me: [Alex Moreno]` when `me:` is empty.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom actions [--initiative] [--platform] [--community] [--owner] [--due-before]`, `fathom actions done <id>`, `fathom actions waiting [--nudge]`, `fathom actions priority <id> high|medium|low|none`, `fathom actions snooze <id> tomorrow|monday|next-week|3d|2w|YYYY-MM-DD|none`, `fathom actions repeat <id> every week|none` |
| Web UI | Actions screen (a filterable table where ticking an item writes back to its source), with a **Waiting on others** view (`GET /api/waiting-on`; if `me:` is not set it asks for your names and saves them, `POST /api/me`); a Waiting on others card on Today; due items shown on initiative and platform cards |
| MCP | `list_actions` (read), `update_action` (write), resource `fathom://actions` |

## What it touches
- **Agents:** `actions`.
- **Vault:** `actions.md`, which is generated.

## Acceptance criteria
- [x] Ticking an item in the web UI changes exactly its source line and regenerates `actions.md` (the Actions screen, `POST /api/actions/{id}`; the CLI does the same with `fathom actions done <id>`).
- [x] An item with no owner or due date appears in the "needs attention" group.
- [x] With `me:` set, open items owned by others are listed by person, most overdue first, with a nudge; your own are left out whichever alias they use (`tests/test_waiting_on.py`).
- [x] Priority, repeat and snooze signs are read in any order and rewritten without touching the rest of the line; ticking a repeating item adds the next occurrence once; a snoozed item leaves the open lists until its date (`tests/test_action_extras.py`).
- [x] Hand-edits to `actions.md` are detected and the user is warned that the file is generated.

## Known limits
- Built for other tools: the MCP read tool `list_actions` and the resource `fathom://actions` ([F-012](F-012-mcp-server.md)); ticking an item from an MCP client waits for the `write` group. The web Actions screen lists open, needs-attention and done items by due date, filters by owner and text, and ticks or reopens an item; an item whose id appears twice cannot be ticked there until the duplicate is fixed.
- Editing only `wiki/actions.md` does not trigger a refresh. A hand edit is detected on the next turn that changes a wiki page, and the file is then regenerated (the edit stays in git history).
