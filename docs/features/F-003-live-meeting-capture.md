# F-003: Live meeting capture and notes

| | |
|---|---|
| **Status** | In progress |
| **Phase** | 1 (web "Meeting mode" in phase 2) |
| **Depends on** | F-001, F-002, F-005; F-007 (optional, for attendees) |
| **Decisions** | [ADR-0008](../decisions/0008-meeting-capture-typed-plus-transcript.md) |

## Summary
During a meeting, the owner types quick comments while people are speaking. At the end, Fathom writes meeting notes for the owner, works out who said what, and **asks questions until the information is complete**. Then it compiles everything into the knowledge network.

## Why
Taking proper notes during a meeting means not listening. Quick comments are easy to type, but on their own they lose context: who said it, and was it decided? (Principle 7: ask, don't guess.)

## User stories
- As the owner, I start a meeting from my calendar event, so attendees are known in advance.
- As the owner, I type short comments with no delay and no interruptions.
- As the owner, at the end I get clean notes. I'm asked only about what's missing or uncertain.
- As the owner, I can stop answering questions and continue later.

## Behaviour
1. **Start.** Run `fathom meeting start [--event <id>]` or use "Start meeting" in the web UI. If a calendar event is linked, the title, time and attendees are filled in. This creates `raw/meetings/YYYY-MM-DD-<slug>.capture.md`.
2. **During.** Each comment is appended at once as `- [14:05:12] <text>`. **No LLM runs during capture.** Optional markers:
   - `!` decision
   - `?` open question
   - `>` action
   - `@name` person
3. **End.** The capture is sealed and cannot be changed afterwards. If a platform transcript exists (from any online meeting tool, as `.vtt`/`.docx`/`.txt` with speaker names), the owner attaches it, and it is saved next to the capture.
4. **Draft.** The meetings agent produces:
   - attendees, matched to people pages, with new people proposed
   - a summary
   - decisions
   - discussion by topic
   - **who said what**: each statement is marked *confirmed* (from the transcript or an `@name`) or *inferred*
   - action items
   - open questions
   - links to related earlier meetings and pages, found through search
5. **Clarify loop.** The agent lists the gaps:
   - statements with no speaker
   - attributions it inferred
   - unknown people
   - decisions that are unclear
   - actions with no owner or date
   - unclear abbreviations

   They are asked **a few at a time**. Answers update the draft, and the loop repeats until nothing is missing or the owner says *skip* or *unknown*, which marks the rest *unconfirmed*. The loop can be paused and picked up later.
6. **Compile.** Once the owner accepts the draft:
   - the meeting page is written
   - the people, organisation, initiative, platform, community and concept pages are updated (`met_at`, positions taken, commitments)
   - action items are added at the source (F-004)
   - the index, log, search index and graph are updated
   - the vault is committed

**Meeting page sections:** Summary, Decisions, Discussion by topic (*"[[Ana Silva]]: concerned the 20% cut delays the rollout"*), Action items, Open questions, My notes (the owner's comments, verbatim).

### The flow in one picture

```mermaid
sequenceDiagram
  actor O as Owner
  participant C as Capture (no LLM)
  participant R as raw/meetings
  participant M as meetings agent
  participant W as wiki
  O->>C: fathom meeting start [--event id]
  loop during the meeting
    O->>C: "! ship the new menu", "> @Barnaby order fish"
    C->>R: append "- [hh:mm:ss] text" at once
  end
  O->>C: /end
  C->>R: seal the capture (+ transcript, if any)
  O->>M: fathom meeting review id
  M->>W: draft: attendees, summary, decisions,<br/>who said what, actions, open questions
  loop until nothing is missing (or skip / unknown)
    M->>O: a few questions about the gaps
    O-->>M: answers
  end
  M->>W: meeting page, tasks at the source,<br/>people / initiative / platform / community pages
  Note over W: refresh + one commit
```

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom meeting start [--event]`, then type lines; `/end`; `fathom meeting review <id>` |
| Web UI | Meeting mode: a large input box, a running list of timestamped comments, attendee chips, and "End & review". Questions appear in the questions panel. |
| MCP | `meeting_capture(meeting_id, text)` (write group) |

## What it touches
- **Vault:** `raw/meetings/*.capture.md`, transcripts, `wiki/meetings/`. Frontmatter: `attendees`, `event_id`, `capture`, `transcript`.
- **Agents:** `meetings`. It uses `contacts` for matching people.
- **Approvals:** none new. Capture is not an agent tool.

## Acceptance criteria
- [x] Typing comments never waits on the network or an LLM; each comment is written to disk within 50 ms.
- [x] After the meeting is sealed, the capture file is never modified again.
- [x] With a speaker-labelled transcript, statements are attributed and marked *confirmed*.
- [x] Every action in the accepted notes has an owner and a due date, or is explicitly marked *unconfirmed*.
- [x] Pausing the clarify loop and resuming it later keeps the answers already given.

## Out of scope
Audio recording and speaker separation (F-016, later; requires consent from everyone recorded).

## Known limits
- Built: `fathom meeting start --event <id>` (calendar link, F-007; takes the title and attendees from today's agenda when the event is there, else one agent turn), and **Start notes** on an event in the web UI's Today screen (the capture records `event_id`). **Remaining:** the MCP tool `meeting_capture` waits for the MCP server's `write` group ([F-012](F-012-mcp-server.md)). The web Meetings screen starts a capture (title and attendees, or from a calendar event on Today), adds timestamped lines, ends it with an optional `.vtt` or `.txt` transcript, and writes the notes; the clarify questions wait in "Waiting for you". All five acceptance criteria are met and tested offline (`tests/test_acceptance_phase1b.py`); the real-model draft is a live test (`-m llm`, `FATHOM_LIVE=1`) that has been written but not run.
- Writes to `raw/` by agents are always denied. A sealed capture and its transcript are made read-only (mode `0444`) by the capture code itself.
- An open capture is kept out of every vault commit, since lines are appended without the vault lock (typing never waits for an agent). It is committed whole by the commit that seals it.
- The 50 ms limit covers the append only. It is measured on the local file system.
