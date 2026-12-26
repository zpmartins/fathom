# F-046: Decision log

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 4 (real use) |
| **Depends on** | F-006 (initiatives and platforms), F-023 (communities), F-014/F-025 (quick capture), F-037/F-040 (capture from email), F-012 (Fathom's MCP server) |
| **Decisions** | None |

## Summary
Every decision in one list, per initiative, platform and community. Decisions come from the `## Decisions` section of meeting notes and from a log page, `wiki/decisions.md`, that quick capture writes for `decision: …`. Each status page gets a generated **Decision log** section, the Progress screen shows them, and `fathom decisions` prints them.

## Why
Decisions were agent prose under `## Recent decisions`, written by hand from meeting notes, with no check that they were all there ([F-006](F-006-initiatives-platforms.md)'s open criterion). Decisions made in chat, by mail or in a coding session had nowhere to go but a note in the inbox.

## User stories
- As the owner, I open an initiative and see every decision its meetings took, newest first, each linked to its meeting.
- As the owner, I type `decision: Atlas moves to eu-west #initiative/atlas` in quick capture (or mail `[fathom decision] …`) and it is on the Atlas page.
- As a coding agent connected to Fathom's MCP server, I record "we chose Postgres for the ledger" with `capture(kind="decision")`.

## Behaviour

```mermaid
flowchart LR
  m["Meeting notes<br/>## Decisions bullets"] --> scan["Refresh after every change<br/>(no model)"]
  c["Quick capture, mail, CLI,<br/>MCP: decision: …"] --> log["wiki/decisions.md<br/>## Logged"]
  log --> scan
  scan --> pages["## Decision log on each<br/>initiative, platform, community"]
  scan --> all["## All decisions<br/>on the log page, by subject"]
  scan --> prog["Progress screen<br/>Decisions card"]
```

- **From meetings:** each bullet under a meeting page's `## Decisions` (not to-do boxes, not "None"), dated by the meeting's `date`, linked to the pages in its `initiatives`, `platforms` and `communities` frontmatter and to any `#initiative/<slug>`, `#platform/<slug>`, `#community/<slug>` tag on the bullet.
- **Logged:** `wiki/decisions.md` keeps one line per decision under `## Logged`: `- 2026-12-19 What was decided #initiative/atlas`. The owner and agents can add lines by hand. Quick capture writes it for the prefix `decision:` (or `decision -`), adds a tag for "in the initiative Atlas"-style words as for to-dos, and commits `fathom: logged decision (<source>): …`. An empty decision is refused.
- **Where they show:** a generated `## Decision log` block on each initiative, platform and community page (newest 15, then "… N older in [[decisions]]"); a generated `## All decisions` block at the end of the log page, grouped by page (A to Z, a decision for two pages under both) and "Not linked to a page"; a **Decisions** card on the Progress screen for each initiative, platform and community. The log page is created the first time there is a decision.
- `## Recent decisions` stays for the agents' short summary in their own words.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom decisions [--page <initiative/platform/community>] [--json]`; `fathom capture "decision: …"` |
| Web UI | Quick capture `decision: …`; Progress → an initiative, platform or community → **Decisions** card (named Decisions, Decision log or Standing orders by naming style) |
| Email | `[fathom decision] …` in the subject (typed tag, [F-040](F-040-typed-subject-tags.md)), or `decision:` in a plain-tagged subject |
| MCP | `capture` tool (group `capture`): `kind: "decision"`, or text starting `decision:` |

## What it touches
- **Vault:** new page `wiki/decisions.md` (`type: decision-log`); new generated blocks `decisions` (status pages) and `decisions-all` (log page). See [vault format](../architecture/vault-format.md).
- **Agents:** skills `initiative-page`, `platform-page`, `community-page` and `meeting-notes` describe the new block and one decision per bullet.
- **Configuration:** none.
- **Approvals:** no new tool; the MCP `capture` tool takes one more kind.

## Acceptance criteria
- [x] A decision under a tagged meeting's `## Decisions` is listed on each page the meeting names, with the meeting's date and link (`tests/test_decisions.py`).
- [x] `decision: …` in quick capture, the CLI, mail and MCP writes one line to the log page and lists it on the pages its tags name.
- [x] To-do boxes and "None" under `## Decisions` are not decisions.
- [x] The Progress screen shows each page's decisions.
- [x] F-006's decisions criterion is met.

## Out of scope
- Superseding a decision (a later one that replaces it) and decision states (proposed, accepted, reverted).
- Decisions from issues or team wiki pages.
