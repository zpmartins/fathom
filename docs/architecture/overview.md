# Architecture overview

For the whole system on two pages of diagrams, see the [functional map](functional-map.md) (what the user sees) and the [technical map](technical-map.md) (how it is built).

## The big picture

```mermaid
flowchart TB
  subgraph interfaces[Interfaces]
    cli[CLI: fathom ...]
    web[Web UI: fathom serve]
    mcpsrv[MCP server: fathom mcp]
  end

  subgraph core[Core: fathom.core]
    orch[Orchestrator<br/>Deep Agents main agent<br/>memory AGENTS.md, skills, ask_user, graph, search]
    reg[Agent registry<br/>agents/name folders become subagents]
    appr{{Approval middleware<br/>approvals.yaml: allow, ask, deny}}
    misc[Routines + scheduler<br/>Meeting capture<br/>Graph builder]
    orch -->|task tool: delegation| reg
    reg --> appr
    orch --> appr
  end

  subgraph data[Data and services]
    vault[(Vault, git<br/>raw/ wiki/ AGENTS.md)]
    vec[(Vector index<br/>SQLite .index/, rebuildable)]
    mcpc[MCP clients<br/>mail, calendar, Chrome DevTools,<br/>corporate MCPs, http_request]
  end

  llm[LLM + embedding providers<br/>model profiles: any provider or OpenAI-compatible]

  interfaces --> orch
  appr --> vault
  appr --> mcpc
  vault --> vec
  core -.-> llm
  vec -.-> llm
```

## Components

| Component | Responsibility | Detail |
|---|---|---|
| **Core (`fathom.core`)** | All logic. The three interfaces are thin layers over it. | this page |
| **Orchestrator** | Talks to the user, delegates to agents, asks clarifying questions | [agent contract](agent-contract.md) |
| **Agent registry** | Discovers `agents/<name>/` folders and turns them into Deep Agents subagents | [agent contract](agent-contract.md) |
| **Vault** | Files that are the source of truth, under git | [vault format](vault-format.md) |
| **Approval middleware** | Decides allow, ask or deny for every tool call | [approval policy](approval-policy.md) |
| **Configuration** | Model profiles, MCP servers, systems, routines, secrets | [configuration](configuration.md) |
| **Vector index** | Hybrid search (SQLite, sqlite-vec and FTS5), related pages, duplicate detection. Falls back to keywords when no embedding model is available | [F-010](../features/F-010-vector-search.md) |
| **Graph builder** | Turns links and frontmatter into a network, Mermaid diagrams and HTML | [F-009](../features/F-009-network-graph.md) |
| **Derived refresh** | After each session and before its single commit, regenerates `actions.md`, the graph, the initiative, platform, community and people blocks and the three portfolio tables; the search index syncs after the commit. Problems come back as `! ...` warnings | [vault format](vault-format.md) |
| **Meeting capture** | Appends timestamped comments during a meeting, with no LLM involved | [F-003](../features/F-003-live-meeting-capture.md) |
| **MCP hub** | Starts the MCP servers in `mcp.json` on demand, keeps one session per server, turns their tools into synchronous tools with a timeout, and masks secret values in results | [configuration](configuration.md#mcpjson) |
| **Corporate systems** | System pages, `http_request` and the web-system wrapper around Chrome DevTools; the limit gate that raises decisions | [F-008](../features/F-008-corporate-systems.md), [approval policy](approval-policy.md#limits-on-exploring-external-systems) |
| **Owner answers and notes** | Records every answer and approval comment (`owner_answers` in `state.sqlite`); working notes on subject pages, written only from those answers | [vault format](vault-format.md#working-notes) |
| **Routines and scheduler** | Routine files run by the orchestrator (`fathom run`); the inbox routine runs one thread per email; `fathom serve` runs them on their schedules (APScheduler, in-process) and writes `routines.log` | [F-015](../features/F-015-cli-and-routines.md) |
| **Attention page** | `wiki/attention.md`: questions and approvals waiting, emails not placed, notes learned, tasks due; refreshed after every session | [vault format](vault-format.md#attention-page) |
| **Usage and budget** | Records every chat model call's tokens and cost (`usage.sqlite`) and refuses calls once the month's budget is spent; asks at the limit of a request, an agent or a model | [configuration](configuration.md#usage-and-the-monthly-budget) |
| **History and undo** | A commit's diff, and undoing it as a new commit (`fathom.core.history`) | [vault format](vault-format.md) |
| **Notices, backup, digest** | One-line notices when a scheduled routine waits or fails (`notify:`); pushing the vault to a git remote (`backup:`); the weekly "what changed" page (`digest:`), all scheduled by `fathom serve` | [configuration](configuration.md#notifications) |
| **Notes import** | Copies an Obsidian, Notion or Markdown archive into `raw/imports/` and tracks its ingest, note by note | [F-017](../features/F-017-notes-import.md) |
| **Interfaces** | CLI, web UI (FastAPI + React) and MCP server | [F-015](../features/F-015-cli-and-routines.md), [F-011](../features/F-011-web-ui.md), [F-012](../features/F-012-mcp-server.md) |

## Technology

| Concern | Choice | Decision |
|---|---|---|
| Language and tooling | Python 3.11+, `uv` | none |
| Agent framework | LangChain **Deep Agents** (`deepagents` ≥ 0.7) on LangGraph | [ADR-0002](../decisions/0002-deep-agents.md) |
| Knowledge model | Karpathy LLM Wiki: markdown pages and git | [ADR-0001](../decisions/0001-llm-wiki-pattern.md), [ADR-0003](../decisions/0003-markdown-git-source-of-truth.md) |
| LLMs | Model profiles: any LangChain provider or OpenAI-compatible endpoint | [ADR-0004](../decisions/0004-provider-neutral-models.md) |
| Vector store | SQLite (sqlite-vec + FTS5), embedded | [ADR-0010](../decisions/0010-sqlite-vector-store.md) |
| MCP (as client) | Official `mcp` Python SDK 2 client sessions, held by Fathom's MCP hub on a background event loop; they open with the `initialize` handshake every server knows | none |
| HTTP (API systems) | `httpx`, redirects off | none |
| Scheduler | APScheduler 3 (in-process, one routine at a time) | none |
| Deployment | One Docker image and `compose.yaml`, vault and home as bind mounts | [ADR-0012](../decisions/0012-docker-deployment.md) |
| MCP (as server) | Official `mcp` Python SDK 2 (`MCPServer`) | [ADR-0009](../decisions/0009-mcp-server-exposure-groups.md) |
| Web | FastAPI + React/TypeScript (Vite) | [ADR-0006](../decisions/0006-fastapi-react-web-ui.md) |
| Approvals | Tool-call middleware driven by policy; unknown tools need approval | [ADR-0007](../decisions/0007-approval-policy-fail-closed.md) |
| Conversation state | LangGraph checkpointer (SQLite) | none |

## Agent file-system wiring

```mermaid
flowchart LR
  tools[Agent file tools<br/>read_file, write_file, edit_file, ...] --> comp{CompositeBackend<br/>route by path}
  comp -->|"/vault/..."| fs[FilesystemBackend<br/>root = vault, virtual_mode<br/>real files]
  comp -->|anything else| st[StateBackend<br/>scratch, per thread]
  fs -. locked deny .-> raw["/vault/raw/**<br/>never written by file tools"]
```

## Main flows

- **Ingest:** a source arrives (from `fathom ingest`, `fathom import notes`, `save_source` or a meeting capture; MCP `add_source` comes with the MCP server's `write` group). An agent summarises it and updates the affected pages, `index.md` and `log.md`. The search index is updated, the graph is rebuilt, and the vault is committed.
- **Query:** the user (or an MCP client) asks a question. The orchestrator reads `index.md`, runs `search_wiki`, reads the relevant pages, and answers with citations. A good answer can be saved as `wiki/analyses/…`.
- **After every session:** the generated files and blocks are refreshed, the vault is committed once, then the search index is synced. Warnings are printed as `! ...`.
- **Scheduled inbox:** `fathom serve` (or `fathom run inbox`) asks `inbox-calendar` for the new message ids, then handles each email in one turn on its own thread. An email that needs the owner (a question, an approval or a note to confirm) waits on its thread, and the others go on. The next `fathom chat` lists what waits and resumes each from the same point.
- **Tool call:** an agent calls a tool. The approval middleware evaluates the policy. If the decision is `ask`, the call is interrupted and the user answers in the CLI or the web UI (an MCP client cannot answer yet; its call is refused), then the call runs or is rejected. Every decision is logged.

### The main flows in pictures

After every session:

```mermaid
sequenceDiagram
  participant S as Session (one turn)
  participant R as Derived refresh
  participant G as Vault git
  participant I as Search index
  S->>S: agents read and edit pages
  S->>R: turn ends (done, paused or incomplete)
  R->>R: actions.md, graph, initiative / platform / community / people blocks,<br/>portfolio tables, attention.md
  R-->>S: problems as "! ..." warnings
  R->>G: one commit for the whole session
  G->>I: sync the search index
```

A tool call:

```mermaid
sequenceDiagram
  participant A as Agent
  participant M as Approval middleware
  participant O as Owner
  participant T as Tool
  participant L as audit.jsonl
  A->>M: call tool(args)
  M->>M: locked rules, then the most specific rule,<br/>then floors (they only tighten)
  alt allow
    M->>T: run
  else ask
    M->>O: interrupt: approve / reject / edit / always
    O-->>M: decision + optional comment
    M->>T: run (if approved or edited)
  else deny
    M-->>A: blocked
  end
  M->>L: decision, source, rule, comment
  T-->>A: result, secrets masked
```

The scheduled inbox:

```mermaid
sequenceDiagram
  participant S as fathom serve / run inbox
  participant IC as inbox-calendar
  participant T as One thread per email
  participant St as inbox-state.json
  S->>IC: list new message ids (list only, JSON)
  IC-->>S: ids
  S->>St: skip ids already processed
  loop each new email
    S->>T: Handle email id + the inbox routine's rules
    alt done
      T->>St: record as handled
    else needs the owner
      T->>St: record as waiting (it waits on its own thread)
    else failed
      Note over T,St: not recorded: retried next run
    end
  end
  S-->>S: Inbox: n handled, m waiting for you, k failed.
```

## Repository layout (planned)

```
src/fathom/core/        registry, agent factory, vault, config, approvals, graph, search, capture, routines
src/fathom/cli/         Typer CLI
src/fathom/web/         FastAPI app (serves built frontend)
src/fathom/mcp_server/  MCP server
web/                React + TypeScript frontend
agents/             one folder per agent (built-in agents ship here)
skills/             shared skills (ingest, query, lint, page-conventions)
routines/           routine prompts
templates/          vault template (AGENTS.md, folders), new-agent template
tests/              offline tests (fake chat model, temp vaults)
docs/               this documentation
```
