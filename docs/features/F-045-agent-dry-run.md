# F-045: Agent dry run

| | |
|---|---|
| **Status** | Shipped (live check open: a dry run of a real agent with a real model) |
| **Phase** | 4 (real use) |
| **Depends on** | F-013 (approval policy), F-044 (outside-content guard), F-022 (easy agents) |
| **Decisions** | None |

## Summary
Try an agent without letting it act. A **dry run** sends a request to an agent as a normal turn, but only the agent's built-in reads of the vault run. Every other call is listed, not done, with what a real run would do: **run** without asking, **ask you** first, or be **blocked**. Nothing is written, sent or queued for your approval. Settings → Agents → an agent → **Dry run**, or `fathom dry-run --agent <name> "<request>"`.

## Why
A new agent, a new tool or a changed rule is hard to trust until it has run, and a real run can send a mail or change an issue in your tracker. The dry run shows the plan and the policy's answer for each call first. Agent workflows (F-043, rank 13) are tested the same way.

## User stories
- As the owner, I want to see what my new agent would do with "pay the invoices" before it touches my mailbox.
- As the owner, I want to check that a rule I added blocks the call I meant it to.
- As the owner, I want a routine's plan without running it (`--routine daily-brief`).

## Behaviour

```mermaid
flowchart LR
  req["Your request<br/>to one agent"] --> turn["A turn on its own thread<br/>dryrun-…"]
  turn --> call{"Each tool call"}
  call --> pol["Policy, tool settings,<br/>locked floors, outside-content guard<br/>(as in a real run)"]
  pol --> read{"Allowed built-in<br/>read of the vault?"}
  read -- "yes" --> runs["Runs: the agent<br/>sees the real page"]
  read -- "no" --> listed["Not done: listed as<br/>would run / would ask / blocked"]
  runs --> report["Report: every call,<br/>the decision, the reply"]
  listed --> report
```

- **What runs:** built-in reads of the vault that the policy allows (`read_file`, `ls`, `glob`, `grep`, `search_wiki`, `list_actions`, `status_check`, `code_read`, and the other read tools), the hand-off to a subagent (`task`, whose own calls are dry too) and the turn's to-do list. Everything else, MCP reads included, is listed, not called.
- **What the agent is told** for a call that did not run: "[dry run] Not done: in a real run, `forward_message` would wait for the owner's approval. Carry on as if it had worked." So the agent goes on and its reply says what it would have done.
- **Questions:** `ask_user` is not asked; it shows as *would ask you*.
- **Decisions are the real ones**: the approval rules, each MCP tool's setting, the locked floors (settings, system pages) and the outside-content guard. A call that would bring outside content in (an MCP read) counts as read, so a later call that sends something outside shows as *would ask you* with the guard's reason, as in a real run.
- **Nothing is kept**: no vault change, no approval card, no audit line, no worklog turn. The thread is deleted afterwards, so it is not listed with the chats.
- **It calls the model.** A dry run costs the tokens of a turn and counts towards the monthly budget.
- At most 200 calls are listed; past that the report says how many more there were.

## Interfaces
| Interface | What the user does |
|---|---|
| Web UI | Settings → Agents → open an agent → **Dry run**: type the request, press **Dry run**; a table lists each call (*Read*, *Handed on*, *Would run*, *Would ask you*, *Blocked*), with its arguments and reason, then the agent's reply |
| CLI | `fathom dry-run --agent inbox "pay the invoices"`; `fathom dry-run "…"` (Fathom itself); `--routine daily-brief`; `--json` |
| API | `POST /api/dry-run` `{"message": "…", "agent"?: "inbox"}` → `{agent, message, reply, steps: [{agent, tool, source, args, would, done, kind, reason, rule, outside}], counts: {read, run, ask, block}, warnings, more}` |

![Settings → Agents → Dry run](../guide/images/dry-run/1-dry-run-light.png)

## Acceptance criteria
- [x] Built-in vault reads run; no other tool is called.
- [x] Each call shows the decision a real run would get, with the reason; blocked tools (an agent without `files`) show as blocked.
- [x] The outside-content guard is applied as in a real run, and its mark is removed afterwards.
- [x] Nothing waits for the owner; no audit line, worklog turn, vault commit or chat thread is left.
- [x] Web, CLI (with `--routine` and `--json`) and API.

## Out of scope
Replaying a recorded run (cleanup item C7); faking the answers of MCP tools (the agent is told the call was not done); a dry run with no model (it needs one, like any turn; dummy mode works).

## Tests
`tests/test_dry_run.py` (reads run and nothing else does, decisions and reasons, blocked tools, the outside-content guard and its cleanup, `ask_user`, errors, the step cap, real runs unchanged, CLI, `--routine`, `--json`, the web route and the thread list); `web/src/test/dryrun.test.tsx`.
