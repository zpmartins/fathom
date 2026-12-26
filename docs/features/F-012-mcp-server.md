# F-012: Fathom as an MCP server

| | |
|---|---|
| **Status** | Shipped: the `read` and `capture` groups, resources, stdio and HTTP (2026-12-10); the `write` group and approval waiting in [F-028](F-028-mcp-write.md); the `agents` group and prompts (2026-12-22). MCP elicitation is not built |
| **Phase** | 2 |
| **Depends on** | F-001, F-010, F-013 |
| **Decisions** | [ADR-0009](../decisions/0009-mcp-server-exposure-groups.md) |

## Summary
Fathom exposes its knowledge and agents as an MCP server, so other tools can use them: Claude Desktop, Claude Code, IDEs and other agents.

## Behaviour
- `fathom mcp` runs over **stdio**. Over **streamable HTTP**, it is served at `/mcp` inside `fathom serve`, on localhost only, with a bearer token from `fathom mcp token`.
- It is built with the official `mcp` Python SDK 2 (`MCPServer`) on top of `fathom.core`.

**Tool groups**, enabled in `config.yaml` under `mcp_server.expose` (default when the key is missing: `[read]`; a new `config.yaml` has `[read, capture]`). An unknown group is reported as a warning by `fathom mcp` and ignored.

| Group | Tools |
|---|---|
| read | `search_knowledge`, `read_page`, `list_pages`, `related_pages`, `graph_neighbors`, `initiative_status`, `platform_status`, `community_status`, `list_actions`, `get_person`, `recent_activity` |
| capture | `capture(text, kind)`: adds a to-do or a note to the inbox page `wiki/inbox.md`, or with `kind: "log"` (or text starting `log:`) a worklog line to `wiki/worklog/<day>.md` ([F-021](F-021-worklog.md)), and commits it, like the web UI's quick capture (see [F-011](F-011-web-ui.md)). It never waits for a running agent turn: while one holds the vault it answers "Not added: Fathom is busy" so the client can try again. Allowed for `source: fathom-mcp` by the shipped `approvals.yaml`. **Upgrading:** add `capture` to `mcp_server.expose` and the rule `{source: fathom-mcp, tool: capture, decision: allow}` to `approvals.yaml`; without the rule the call is refused (it would ask, and MCP calls cannot wait yet). |
| write | `add_decision`, `add_source`, `update_action`, `approval_status` ([F-028](F-028-mcp-write.md)): each write waits for the owner when the policy asks |
| agents | `ask(question)`, `run_agent(agent, task)`, `run_routine(name)`, `agent_status(thread_id)`, and `agent_<name>(task)` for each enabled agent with `mcp_expose: true` (hyphens become `_`; listed when the server starts) |

**Resources:** `fathom://wiki/{name}` (a wiki page by name; the MCP SDK's templates match one path segment, so not by path), `fathom://index`, `fathom://log`, `fathom://actions`, `fathom://initiatives/{slug}`, `fathom://platforms/{slug}`, `fathom://communities/{slug}`. Each is checked by the policy as the matching read tool.

**What the read tools do (built):**
- `search_knowledge(query, limit, type, initiative, platform, community, person, since)`: the same hybrid search as `fathom search` (keywords only when no embedding model is set).
- `read_page(page)`: one page under `wiki/` by name, title, `[[link]]` or `wiki/...md` path. A page outside `wiki/` (including through a symlink) is not read. Long pages are cut at 60,000 characters.
- `list_pages(folder, type)`: `- [[page]] (type) — title` lines, at most 500.
- `related_pages`, `graph_neighbors`, `list_actions`: as the agents' tools of the same purpose.
- `initiative_status(name)` / `platform_status(name)` / `community_status(name)`: without a name, the portfolio table; with one, the page and the problems `status_check` finds. Communities ([F-023](F-023-communities.md)) have no status column. `list_actions` also takes `community`.
- `get_person(name)`: the person page and the platforms, initiatives, communities and open tasks they are involved in.
- `recent_activity(days)`: vault commits and routine runs in the last 1–90 days.

Read tools never change the vault, and read nothing outside `wiki/`: search leaves out `raw/`, and a page reached through a symlink out of `wiki/` is skipped. A search query goes to the configured embedding model, as `fathom search` does. Every result has every known secret value masked (`.env`, retired values, system and model keys), before any cut, and a secret cut at the edge of a search snippet is masked too. `config.yaml` changes (a new vault, a new embedding model) apply without a restart; a broken `approvals.yaml` refuses calls but does not stop `fathom serve`.

**Connecting a client:**
- **stdio** (Claude Desktop, Claude Code): the client runs `fathom mcp`, for example `{"mcpServers": {"fathom": {"command": "fathom", "args": ["mcp"]}}}` (with `uv run --directory <repo> fathom mcp` from a checkout).
- **HTTP**: `fathom serve` serves `http://127.0.0.1:8765/mcp` (turn off with `mcp_server.http.enabled: false`). Clients send `Authorization: Bearer <token>`; `fathom mcp token` prints the token (kept in `mcp_token` in the Fathom home, mode 0600). It is not the web UI's token: neither opens the other.

**What the agents tools do (built):**

```mermaid
sequenceDiagram
    participant C as MCP client (Claude Code)
    participant F as fathom serve (/mcp)
    participant A as Fathom agent
    participant O as You (Waiting for you)
    C->>F: run_agent("researcher", "find the Atlas risks")
    F->>F: policy (source fathom-mcp), new thread mcp-claude-code-…, marked as outside text
    F->>A: one model turn on that thread
    alt it only reads the vault
        A-->>F: answer
        F-->>C: {"status": "done", "answer": …}
    else it would send or change something outside
        A->>O: approval card (amber: outside text from MCP client claude-code)
        F-->>C: {"status": "waiting_for_owner", "thread_id": …}
        O->>A: approve or reject
        C->>F: agent_status(thread_id)
        F-->>C: {"status": "done", "answer": …}
    end
```

- `ask(question)`: the main assistant answers, as in Chat. `run_agent(agent, task)` and `agent_<name>(task)`: one agent the owner offers (Settings → Agents → **Offer to other tools**, or `mcp_expose: true` in its `agent.yaml`); any other name is refused with the list of offered agents. `run_routine(name)`: a switched-on routine runs now, on its thread for today, as `fathom run` does.
- Each ask or agent call is one model turn on a **new thread of the owner's session**, `mcp-<client>-<12 hex>`: it shows in Chat, its questions show in Waiting for you, and it costs a turn's tokens (the budget applies). The request is at most 8,000 characters.
- **The request counts as outside text** ([F-044](F-044-outside-content-guard.md)): the thread is marked "MCP client <name>" before the turn starts, so every step that would send or change something outside the vault asks the owner, even when its tool is set to Run, and such cards offer no "always".
- A turn that stops for the owner answers `{"status": "waiting_for_owner", "thread_id": …}` at once; the owner answers in Waiting for you, and the turn goes on there. `agent_status(thread_id)` then gives `done` and the last answer. It reads only `mcp-…` threads and the routine runs these calls started since `fathom serve` started. An answer can hold anything the assistant or agent can read (mail an agent fetched, say), so offer agents, and turn on the group, only for tools you trust with that.
- **Only inside `fathom serve`.** A turn needs the session `fathom serve` holds, so these tools answer over HTTP (`/mcp`). Over stdio (`fathom mcp`) they answer how to connect over HTTP instead, and `fathom mcp` prints a note. A call made while another turn runs is not queued: it answers "Fathom is busy" and the client tries again.
- The shipped `approvals.yaml` allows these tools for `source: fathom-mcp`, since the group is off until `agents` is added to `mcp_server.expose`. A home made before this has no such rule: calls are refused with the rule to add, `{source: fathom-mcp, tool: "ask|run_agent|run_routine|agent_status|agent_*", decision: allow}`.
- A newly offered agent is reached with `run_agent` at once; its own `agent_<name>` tool is listed after `fathom serve` restarts. An agent named `status` has no `agent_status` tool of its own (the name is taken); `run_agent` reaches it.

**Prompts** (with the `read` group): `daily-brief`, `meeting-prep(event)`, `initiative-review(initiative)`. Each is text for the client's own model that says which of Fathom's read tools to use and what to write; no Fathom model turn runs.

**Approvals:**
- Every call goes through the [approval policy](../architecture/approval-policy.md) with `source: fathom-mcp` and `agent: mcp-client:<client name>`. The name is the one the client sends, so it labels calls in the audit but is not proof of who called: keep per-client allow rules for convenience, not security. The shipped `approvals.yaml` allows the read tools. A home made before this has no such rule, so its `default: ask` applies; a read call that would ask is refused with the rule to add (only write calls wait, F-028).
- If a call needs approval, it returns `{"status": "pending_approval", "approval_id": …}`, and the item appears in Fathom's approvals panel.
- MCP elicitation (the client showing the question to its user) is not built: questions wait in Fathom's Waiting for you.
- Every call is logged with the client's name.

## Acceptance criteria
- [x] With the default config, only the read tools are listed.
- [x] Every call is audited with the client's name, and results mask every known secret.
- [x] A write tool that needs approval returns `pending_approval`, and does not run until the owner approves (F-028).
- [x] Setting `mcp_expose: true` on a new agent makes `agent_<name>` appear after a reload (a restart of `fathom serve`); `run_agent` reaches it at once.
- [x] An agent call's request counts as outside text: whatever the turn would send or change outside the vault waits for the owner.
- [x] Over stdio, agent calls say how to connect over HTTP; a call during another turn answers busy.
