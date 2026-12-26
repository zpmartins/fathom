# F-007: Email and calendar

| | |
|---|---|
| **Status** | Shipped (the live model check is open) |
| **Phase** | 1 |
| **Depends on** | F-013, F-014 |

## Summary
Email triage and meeting preparation, using the owner's existing email and calendar MCP server.

## Why
Email and the calendar are where new commitments arrive. Keeping on top of them is part of "having everything under control".

## User stories
- As the owner, my daily brief tells me which emails need me, what's on today, and what to prepare.
- As the owner, before a meeting I get a brief with the attendees (from their people pages), the related initiative and platform status, open actions, and the last meeting with them.
- As the owner, I can ask Fathom to draft a reply. The draft waits for me to review and edit under **Replies to review**; Send sends exactly that text, and the send itself still needs my approval (by default).

## Behaviour
- The `inbox-calendar` agent uses the MCP server(s) set in `mcp.json`. **Fathom contains no code specific to any email or calendar provider.**
- **Triage:**
  - classifies new mail as needs-reply, FYI, action, or ignore
  - proposes action items (F-004)
  - saves important emails as raw sources with `save_source(kind="email")` so wiki pages can cite them
- **Meeting prep:** see [Meeting prep](#meeting-prep) below; a meeting capture can be started from an event and is linked to it (F-003).
- **Defaults:** read, search and list run freely (mail and calendar). Send, reply, forward and any calendar change need approval. Trash and delete are denied. All of these can be changed in [approvals](../architecture/approval-policy.md).
- **Remembered answers**. When no working note covers an email, the agent asks. The owner's answer, or a comment on an approval, becomes a **working note** on the subject pages it concerns (people, orgs, platforms, initiatives), after the owner confirms it. The next email in the same context (the pages it touches) is handled by that note, with no question. Only the owner's words create notes; an email never does, and a note never loosens an approval. See [vault format](../architecture/vault-format.md#working-notes).
- **The scheduled inbox** (`fathom run inbox`, or on a schedule under `fathom serve`): the `inbox` routine lists the new message ids, then handles each email in one turn on its own thread. An email waiting for the owner (a question, an approval, a note to confirm) pauses only its own thread; the others are handled in the same run. Each email is handled once (`inbox-state.json` in the Fathom home); a failed one is retried by the next run. It prints `Inbox: <n> handled, <m> waiting for you, <k> failed.` The body of `routines/inbox.md` is passed with every email as its rules, so editing that file changes how the inbox is handled.
  - **The list step only lists.** Its turn saves, files, changes, drafts and sends nothing, and asks the owner nothing; each email is handled later in its own turn. If a list step is left waiting for the owner anyway, it never blocks the inbox: it stays listed for `fathom chat`, and later runs that day list on a fresh thread (`inbox-<date>-list-<n>`).
  - **Message ids must be plain tokens**: 1 to 256 characters, letters, digits and `. _ @ < > + = / : -` only, no spaces. An id comes from the mail and is put into a turn, so an id that is not a token (a sentence, a newline, an empty string) is skipped with the warning `inbox: skipped a message with an unusable id`, and that email is not handled.
- **Attention page:** `wiki/attention.md` lists questions and approvals waiting, emails not placed, notes learned and tasks due, refreshed after every session. `fathom chat` offers to answer what is waiting when it starts.

### Meeting prep

For an event on today's agenda (`<home>/agenda/<date>.json`), the prep is gathered from the vault with **no model call** (`core/prep.py`):

- **Who:** each attendee, with their role and organisation when they have a person page (matched by name, alias, email or page name).
- **Their open to-dos:** open tasks owned by an attendee, most urgent first (up to 12), overdue ones marked.
- **Last met:** the three most recent meeting pages before today that share an attendee, with the first paragraph of their summary.
- **Goals involved:** the initiatives those to-dos and meetings belong to, with their status and its reason.

It shows under **Prep** on each Today event (opened by itself when the meeting starts within `prep.minutes_before`), from `GET /api/today/prep/{event_id}`, and in a terminal with `fathom prep` (the next meeting) or `fathom prep <event>`. `fathom prep --ai <event>`, or an event that is not on today's agenda, asks the agent for a written brief instead, as before. A few minutes before each meeting `fathom serve` sends a notice through `notify:` ([configuration](../architecture/configuration.md#meeting-prep-notices)); it names nothing about the meeting unless `prep.details` is `true`.

### The flow in one picture

```mermaid
flowchart TD
  start[fathom run inbox<br/>or fathom serve] --> list[List step: new message ids only<br/>files nothing, asks nothing]
  list --> valid{Id is a plain token?}
  valid -->|no| skip[skipped with a warning]
  valid -->|yes| seen{In inbox-state.json?}
  seen -->|yes| done0[skip: already handled]
  seen -->|no| thread[Own thread: inbox-date-hash]
  thread --> ctx[Context pages: sender, org,<br/>thread's platforms and initiatives]
  ctx --> notes[working_notes]
  notes --> covered{A note covers it?}
  covered -->|yes| act[File, tag tasks, draft if a note says so]
  covered -->|no / two notes disagree| q[ask_user: waits on this thread]
  act --> leaves{Anything leaves the vault?}
  leaves -->|send, reply, forward| appr[approval: ask]
  leaves -->|no| ok[handled]
  q --> attention[attention.md + fathom chat]
  appr --> attention
```

### Drafted replies
An agent with the `drafts` tool group (`inbox-calendar`, and the `chat` plugin's agent) saves a reply with `draft_reply` (channel `mail` or `chat`, recipients, subject, body, the id of the message it answers, one line on that message) instead of sending it. The tool only writes `<home>/drafts/<id>.json` (mode 0600, never in the vault), so the default policy allows it. The owner edits the draft in the web UI or with `fathom drafts`. **Send** starts one agent turn on a fresh thread `draft-send-<id>-<random>` that sends the text between markers exactly as written through the MCP server set for mail (or chat) replies (`drafts:` in `config.yaml`, default `mail` and `chat`); that send or reply call is approved like any other. While the send waits, the draft cannot be edited or sent again; after a rejected or failed send, **Edit again** (`fathom drafts reopen`) makes it a draft again, and **Done** (`fathom drafts discard`) removes it.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom run inbox`, `fathom run daily-brief`, `fathom prep [<event>] [--ai]` (the prep for the next or a given meeting; `--ai` for an agent-written brief), `fathom meeting start --event <id>`, `fathom agenda [--refresh]` (today's events, cached in `<home>/agenda/`; the web UI's Today screen shows them), `fathom chat` (answers what is waiting), `fathom drafts list|show|send|reopen|discard` |
| Web UI | Today: **Prep** under each event; Chat (open a routine's thread to read the brief); routine runs in History; Waiting for you (with **Replies to review**); Settings → Schedules |
| MCP | prompts `daily-brief`, `meeting-prep(event)` ([F-012](F-012-mcp-server.md)) |

## What it touches
- **Configuration:** the mail and calendar entries in `mcp.json`.
- **Approvals:** default rules for `mcp:mail` and `mcp:calendar`.
- **Vault:** `raw/email/`, `wiki/sources/`, `## Working notes` on subject pages, `wiki/attention.md`.
- **Fathom home:** `owner_answers` in `state.sqlite`, `inbox-state.json`, `agenda/<date>.json`, `prep-state.json`, `drafts/<id>.json`, `routines/inbox.md` (optional override).

## Acceptance criteria
Tests: `tests/test_acceptance_phase1c.py` (`test_f007_*`).

- [x] With a mock MCP server, triage proposes actions and saves the selected emails as raw sources.
- [x] A send tool call is interrupted for approval under the default policy, and runs only after the owner approves.
- [x] An owner answer becomes a confirmed note on the subject page, and the next email in the same context is filed by that note with no question.
- [x] An email cannot create a note.
- [x] The prep for an event lists its attendees with role and organisation, their open to-dos, the last meetings shared with them and the goals involved, without a model call (`tests/test_prep.py`).
- [x] A notice is sent once per event within `prep.minutes_before` of its start, names nothing unless `details` is on, and an undelivered one is tried again.
- [x] An approval comment reaches the agent and the audit log.
- [x] `draft_reply` saves a draft and sends nothing; Send sends the reviewed text as written in one turn whose send call waits for approval; a draft cannot be changed or sent twice while that approval waits (`tests/test_drafts.py`).
- [x] One email's question doesn't stop the others; the attention page lists it.
- [ ] Live: the orchestrator hands the inbox prompt to `inbox-calendar` with a real model (owner live check).

## Open questions
- The exact tool names of the owner's MCP server. These are set in the approval policy, not in code; check them with `fathom mcp-servers test`.
