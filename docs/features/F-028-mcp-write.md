# F-028: Coding agents file back (MCP write group)

| | |
|---|---|
| **Status** | Shipped (Claude Code filing a decision from a real repository is an owner check) |
| **Phase** | 3 (second brain) |
| **Depends on** | F-012, F-013, F-026 |
| **Decisions** | [ADR-0009](../decisions/0009-mcp-server-exposure-groups.md) |

## Summary
Other tools could read Fathom over MCP but could only add to the inbox. The `write` group lets a coding agent such as Claude Code, working in a repository, file what it learned back into the wiki: a decision on the platform page, a design note or finding as a source, a task ticked off. Every write goes through the approval policy; by default each one **waits for the owner** in Waiting for you instead of being refused, and the agent reads the outcome later.

## Why
In the LLM Wiki pattern the wiki grows from every place work happens; the research on context engineering for agents (Anthropic) treats an agent's notes outside its context window as its long-term memory. A coding agent makes and discovers decisions (a retry policy, a dependency dropped, a risk found) that belong on the platform page, next to the code analysis of F-026 and F-027. MCP calls cannot hold a connection open for an owner who may answer hours later, so the call is queued and answered asynchronously.

## User stories
- As the owner, I tell Claude Code in the billing repository to "file the decision in Fathom", and the decision appears under Recent decisions on the billing platform page once I approve it.
- As the owner, I see waiting write calls in Waiting for you (or `fathom mcp pending`), with the client's name and what it wants to write, and approve or reject each one.
- As the owner, I trust one client for one tool (`agent: mcp-client:claude-code`, `add_decision`, `allow`) so it no longer waits.

## Behaviour
- **Turn it on:** add `write` to `mcp_server.expose` in `config.yaml` (stdio and `/mcp` in `fathom serve`).
- **Tools:**
  - `add_decision(page, decision, why?)`: a line `- <date>: <decision> Why: <why> (filed by <client>)` at the end of `## Recent decisions` on a platform, initiative or community page (the section is added when missing). Other pages are refused. The text is one line of at most 2,000 characters, with `[[`, `]]`, `<!--` and `-->` removed. Derived pages are refreshed, `log.md` gets a `decision` entry, and one vault commit is made.
  - `add_source(title, content, kind="docs")`: a new immutable file under `raw/<kind>/` (at most 200,000 characters), for the next ingest to read into the wiki.
  - `update_action(action_id, done)`: tick or reopen a task by its id.
  - `approval_status(approval_id)`: the state of a waiting call: `pending`, `approved` (with its result), `rejected`, `failed` (with the error), `expired` or `unknown`.
- **Approvals:** each call is checked with `source: fathom-mcp` and `agent: mcp-client:<name>`. The shipped `approvals.yaml` has `ask` for the three write tools and `allow` for `approval_status`.
  - *allow*: the write runs now and the client gets its result.
  - *deny*: refused, as before.
  - *ask*: the call is queued in `<home>/mcp_pending.json` (mode 0600) and the client gets `{"status": "pending_approval", "approval_id": "m-…", "message": …}` at once. Read tools that would ask are still refused with the rule to add.
- **Answering:** Waiting for you lists the waiting calls under **From other tools** (tool, client, time, what it will write, the text of a source), and the badge counts them. **Approve** runs the call now, as the owner; **Reject** drops it. On the command line: `fathom mcp pending [--all] [--json]`, `fathom mcp approve ID`, `fathom mcp reject ID`. A write that cannot be made (a page that is gone) is kept as `failed` with the reason. Both answers are audited with `approver: owner`.
- **Lifetime:** a call nobody answers expires after 7 days; answered calls are kept for 30 days for `approval_status`, then forgotten.
- **Secrets:** everything shown (web, CLI, audit, `approval_status`) has known secret values masked; the queue keeps the client's arguments as sent, so the approved write is the one that was asked for.

## Interfaces
| Interface | What the user does |
|---|---|
| MCP | `add_decision`, `add_source`, `update_action`, `approval_status` (group `write`) |
| CLI | `fathom mcp pending|approve|reject` |
| Web UI | Waiting for you → From other tools |
| API | `GET /api/mcp/pending`, `POST /api/mcp/pending/{id}` (`{"decision": "approve"|"reject"}`) |
| Config | `mcp_server.expose: [..., write]`; rules in `approvals.yaml` |

## What it touches
- **Vault:** subject pages (Recent decisions), `raw/<kind>/`, task lines, `log.md`.
- **Home:** `mcp_pending.json` (and its lock file), `audit.jsonl`.
- **Code:** `core/mcp_write.py` (new), `core/mcp_server.py`, `cli/app.py`, `web/app.py`, `web/src/components/McpCalls.tsx`, `web/src/screens/Approvals.tsx`, `web/src/App.tsx`, `resources/defaults/approvals.yaml`, `resources/defaults/config.yaml`.

## Acceptance criteria
- [x] With `write` exposed, the four tools are listed (`tests/test_mcp_write.py`).
- [x] An `ask` write returns `pending_approval`, changes nothing until approved, then runs; `approval_status` follows it; it can be answered once.
- [x] Reject, a failed write, an `allow` rule for one client, `deny`, and a read that would ask behave as above.
- [x] Old calls expire; answered ones are forgotten after 30 days; the queue file is private; a broken one holds nothing.
- [x] The web list shows masked calls and answers them; the badge counts them (Vitest).
- [ ] Owner check: Claude Code in a real repository files a decision on its platform page.

## Not in this feature
- MCP elicitation (asking the owner inside the client).
- The `agents` group (`ask`, `run_agent`): built in [F-012](F-012-mcp-server.md).
- A `meeting_capture` tool.
