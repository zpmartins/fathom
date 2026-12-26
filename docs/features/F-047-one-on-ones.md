# F-047: 1:1 pages

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 4 (real use) |
| **Depends on** | F-004 (to-dos), F-018 (people), Waiting on others, meeting prep |
| **Decisions** | None |

## Summary
Everything to open before a 1:1, on one card per person: what they owe you, what you owe them, the last meetings you were both in and the questions they left open, and a ready agenda. People → a person → **1:1 with …**, or `fathom one-on-one "Lena Fischer"`. Built from meetings, to-dos and the person's page, with no model; nothing is sent or written.

## Why
Before a 1:1 the owner opens several screens: Waiting on others, the to-do list, the last meeting notes. Items both ways get forgotten, and so do the questions the last meeting left.

## User stories
- As the owner, I open Lena before our weekly and see what she owes me, what I owe her and what we left open last time.
- As the owner, I jot "cover for schema sign-offs" under `## Next 1:1` on Lena's page during the week, and it heads the agenda.
- As the owner, I copy the agenda as Markdown into the meeting page or a chat.

## Behaviour

```mermaid
flowchart LR
  m["Meetings you were both in"] --> v["1:1 card"]
  t["Open to-dos<br/>theirs, and yours that name them<br/>or came from a shared meeting"] --> v
  p["## Next 1:1 on their page<br/>your own points"] --> v
  v --> a["Agenda: your points, overdue both ways,<br/>last time's open questions, due within a week"]
```

- **Who gets a card on their own:** people you met at least twice in the last 60 days (meetings whose `attendees` name you both), most met first, marked **1:1** in the People list (a filter shows only them). `one_on_one: true` on a person page adds someone; `one_on_one: false` leaves them out. Anyone else: **Prepare a 1:1** on their People page.
- **They owe you:** their open to-dos, not snoozed (as in Waiting on others).
- **You owe them:** your open to-dos (owner in `me:` in config.yaml) that link their page, or that are on a meeting page they attended. Without `me:` this side is not shown and the card says how to set it.
- **Last time:** the last three meetings you were both in, with each one's summary; the open questions of the latest one.
- **Agenda:** your points from `## Next 1:1` on their page (in bold), then what they owe that is overdue, what you owe that is overdue, the open questions, and what either side has due within seven days.
- **Copy as Markdown** puts the agenda and both lists on the clipboard.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom one-on-one` (who you meet often) and `fathom one-on-one <name>` (the card as Markdown) |
| Web UI | People: **1:1** marks and a filter; the person's **1:1 with …** card, **Prepare a 1:1**, **Copy as Markdown** (`GET /api/one-on-ones`, `GET /api/people/<stem>/one-on-one`) |
| MCP | none |

## What it touches
- **Vault:** optional `one_on_one: true|false` in person frontmatter and an optional `## Next 1:1` section on a person page ([vault format](../architecture/vault-format.md)). Nothing is generated.
- **Agents, configuration, approvals:** none (`me:` already exists).

## Acceptance criteria
- [x] People met twice or more in 60 days are listed; the frontmatter flag adds or removes someone (`tests/test_one_on_one.py`).
- [x] The card lists both sides, the last meetings and their open questions, and the agenda in the order above.
- [x] Without `me:` there is no "you owe" side.
- [x] CLI and web API return the same view.

## Out of scope
- Writing the agenda into a meeting page by itself, and recurring 1:1 events from the calendar (the meeting prep notice already covers a calendar event).
