# Technical map: how Fathom is built

This page shows Fathom from the inside: the components, how data flows through a turn, where things are stored, the agents, the scheduled jobs, the outside services and CI. For what the user sees, see the [functional map](functional-map.md). For the details of each part, see the [architecture overview](overview.md).

## 1. Components

One Python package (`src/fathom/`) with three thin interfaces over one core. The web UI is a React app built into the package and served by the same process.

```mermaid
flowchart TB
  subgraph IF["Entry points"]
    direction LR
    spa["Web UI<br/>React + Vite · web/src"]
    web["Web API<br/>FastAPI · web/app.py<br/>REST + SSE stream"]
    cli["CLI<br/>Typer · cli/app.py<br/>+ one module per command group"]
    mcps["MCP server<br/>MCPServer · core/mcp_server.py<br/>stdio or /mcp"]
    sched["Scheduler<br/>APScheduler · scheduler.py"]
    spa -->|"bearer web_token"| web
  end
  lo{{"Local only · web/local_only.py<br/>loopback caller + localhost Host,<br/>else 403 (ADR-0017)"}}
  lo -.->|"guards"| web
  lo -.->|"guards /mcp"| mcps

  sess["FathomSession · session.py<br/>threads, interrupts, turn and vault locks,<br/>one commit per turn"]
  agents["Agents · factory.py + registry.py<br/>orchestrator and subagents (Deep Agents)<br/>tools.py, web_tools.py, http_tool.py"]
  mw{{"Approval middleware<br/>policy.py: allow, ask, deny<br/>mcp_tools.py: one setting per MCP tool<br/>settings_guard.py: agents never touch settings<br/>outside_content.py: outside text read → outbound asks"}}
  der["Derived refresh · derived.py<br/>actions, status pages, blocks,<br/>graph, contacts, attention"]
  srch["Search · search/<br/>hybrid vector + keyword"]
  hub["MCP hub · mcp_hub.py<br/>secret values masked,<br/>offered tools recorded"]
  sysg["Corporate systems · systems.py<br/>limit gate, http_request"]
  models["Model profiles · models.py<br/>setup wizards (chat, search) · model_setup.py<br/>usage meter and budget · usage.py<br/>limits that ask · limits.py"]

  web --> sess
  cli --> sess
  sched --> sess
  sess --> agents --> mw
  agents --> models
  mw -->|"file tools (VaultBackend)"| vault
  mw --> hub
  mw --> sysg
  sess --> der --> vault
  sess --> srch
  mcps --> srch
  mcps -->|read| vault

  subgraph ST["Storage"]
    direction LR
    vault[("Vault · git repo<br/>raw/ wiki/ graph/ AGENTS.md")]
    idx[("vault/.index/index.sqlite<br/>sqlite-vec + FTS5")]
    home[("Fathom home · ~/.fathom<br/>config, secrets, state.sqlite, usage.sqlite")]
  end
  srch --> idx
  sess --> home

  subgraph OUT["Outside services"]
    direction LR
    llm["Chat and embedding models"]
    ext["MCP servers<br/>mail, calendar, Chrome DevTools, corporate"]
    apis["Internal HTTP APIs"]
  end
  models -.-> llm
  hub -.-> ext
  sysg -.-> apis
```

Other core modules each own one feature and are called from these: `capture.py` and `meetings.py` (meetings), `agenda.py` (today's calendar cache in `<home>/agenda/`, read by one agent turn), `prep.py` (meeting prep from the vault, and the notice before each meeting), `waiting_on.py` (open to-dos others owe you, by person), `connections.py` (which MCP server and tools do each job Fathom does itself), `plugins.py` (agents and rules for a kind of tool, from `resources/plugins/`), `upgrade.py` (settings from 0.1.0), `history.py` (diffs and undo), `digest.py`, `importer.py`, `backup.py`, `notify.py`, `progress.py` (dashboards), `settings.py` and `policy_edit.py` (Settings), `agent_kit.py` and `agent_files.py` (agents drafted from words, a template or chat, created with their routine and rules; import, export and duplicate, F-022), `approval_hints.py` (always-allow suggestions from `audit.jsonl`), `quick_capture.py` (to-dos and notes into `wiki/inbox.md`), `names.py` (the owner's naming styles in `<home>/names/`; the built-in ones in `resources/names/` are also built into the web app, F-050), `worklog.py` (worklog lines on `wiki/worklog/<day>.md` with names matched to pages, and activity entries read back from commits, `turns.jsonl` and `audit.jsonl`, F-021), `drafts.py` (replies an agent drafted, kept in `<home>/drafts/` until the owner sends or discards them), `attachments.py` (received files into `raw/files/` with a source page and their text, F-020), `redaction.py` (the single source of secret names and masking), `mcp_tools.py` (every tool each MCP server offers and the owner's setting for it, in `<home>/mcp_tools.json`; a tool not set or changed since it was set asks), `settings_guard.py` (the locked floor that denies any call naming the Fathom home, an agents folder or the web server), `outside_content.py` (the outside-content guard: marks a thread in `state.sqlite` once it reads outside content, then raises calls that send or change things outside the vault to ask, F-044), `health.py` (wiki health measures and their weekly history from git, and the link rules `lint_scan` shares, F-024), `code.py` (repositories as sources: read a local clone with git, read-only, and write repository and module pages under `wiki/code/`, F-026), `code_analysis.py` (the functional and technical analysis of a bound repository against the wiki, F-027), `clipper.py` (web pages fetched with checked, pinned addresses and saved as sources in `raw/web/`, F-032, F-044), `images.py` (an ingested image described once by a chat model, saved beside it, F-032), `slides.py` (a page as a Marp deck, F-032), `search/rerank.py` (results ranked again by a personalized PageRank over the page graph and by page dates; `until` and `recent`, F-031), `themes.py` (theme pages in `wiki/themes/` from Louvain communities of the page graph, refreshed nightly, F-030), `gardener.py` (the nightly change set: index lines, superseded facts, `AGENTS.md` additions and archive proposals (F-032) made without a model, kept in `<home>/gardener.json` until the owner accepts or rejects it, F-029), `claims.py` (claim lines: facts with a source and an as-of date, their checks and "as of", F-025), `evals.py` (the owner's evaluation questions, scored without a model; runs saved in `<home>/evals/`), `doctor.py` (the setup check: is a real run ready, with `--connect` asking the providers about keys and models without tokens and starting the MCP servers, F-033), `first_run.py` (the owner's live checks as steps, with their outcomes in `<home>/first-run.json`, F-033), `mail_capture.py` (capture from email: lists tagged mails through the mail tool a plugin declares, with no model, and captures the ones from the safe senders, F-037), `mail_files.py` (a captured mail's files: listed and downloaded by Fathom's code, kept as received files and linked from the capture, or held in `<home>/capture_files/` while it waits for review, F-041), `mail_events.py` (calendar capture: an event read from a mailed capture, created through the calendar MCP tool a plugin or `mail_capture.calendar` names only after the owner presses Add to calendar, F-038), `jira_todos.py` (two-way Jira to-dos: reads the status of issues named by `🎫 KEY` in to-dos, ticks done ones, and offers Move in Jira for ticked ones, through a plugin's `jira_sync:` tools, F-048), `confluence_publish.py` (a status page as a report, previewed and then sent to Confluence through a plugin's `confluence_publish:` tools, F-049), `one_on_one.py` (1:1 view per person: owed both ways, last meetings, agenda; computed on request), `decisions.py` (the decision log: meeting `## Decisions` and `wiki/decisions.md`, listed by the status-page refresh), `tool_overview.py` (Settings → Tool decisions: every bound tool with its decision, from the recorded MCP tool lists, no server started), `dry_run.py` (agent dry runs: a `dryrun-` thread where the approval middleware runs only allowed vault reads and lists every other call with its decision, F-045), `capture_review.py` (captures that wait for the owner when `mail_capture.review` is on, in `<home>/capture_pending.json`, F-039), `workflows.py` (agent workflows: `<home>/workflows/*.yaml` checked and compiled into a LangGraph `StateGraph` whose agent steps are session turns on `workflow-` threads and whose approval stops are interrupts; runs and checkpoints in `<home>/workflows.sqlite`, F-043), `workflow_versions.py` (every saved version of a workflow, what changed in words, and restore, F-043), `workflow_schedules.py` (workflows on a timer from `workflow_schedules:`, run by the scheduler on the routines' thread, F-043), `workflow_assist.py` (the chat that builds a workflow: one model call with no tools, its answer checked like a drawn one, F-043), `remote_agents.py` (remote agents over A2A: the owner's list in `<home>/remote_agents.json`, their Agent Cards, an outbound JSON-RPC client for A2A 1.0 and 0.3, the `ask_remote_agent` tool and the `remote:<name>` decision the approval middleware applies, F-042); `service.py` (the login service: a launchd agent or systemd user unit that runs `fathom serve` at login, F-035), `tracing.py` (optional monitoring in LangSmith: wraps each model run, masks what leaves, off unless `tracing:` is on, F-051), `dummy.py` (dummy mode: a placeholder chat model that turns `call <tool> {json}` lines into tool calls, offline word-hash embeddings, and the switch that keeps MCP servers from starting, F-034), and `demo.py`.

| Layer | Where | Notes |
|---|---|---|
| CLI | `src/fathom/cli/` | `app.py` holds the main commands, the command groups and shared helpers (`clean_errors`, `_agent_call`, `_fail`); each group's commands live in a module of its own (`agents.py`, `approvals.py`, `code.py`, `mcp.py`, `plugins.py`, …), imported at the end of `app.py` to register them; `interact.py` has the interactive approval prompts |
| Web API | `src/fathom/web/` | `local_only.py` refuses any request not from the computer Fathom runs on (ADR-0017); `app.py` builds the app; `work_api.py` (meetings, tasks, history, digest), `today_api.py` (the Today screen), `network_api.py` (people, graph), `import_api.py`, `files_api.py` (received files), `worklog_api.py` (the worklog), `settings_api.py`; `auth.py` tokens; `redact.py` |
| Web UI | `web/` | React screens in `web/src/screens/`, built by Vite to `src/fathom/web/static/` (gitignored) |
| MCP server | `core/mcp_server.py` | Read group: `search_knowledge`, `read_page`, `list_pages`, `related_pages`, `graph_neighbors`, `initiative_status`, `platform_status`, `community_status`, `list_actions`, `get_person`, `recent_activity`; capture group: `capture` (to-dos and notes into `wiki/inbox.md`); write group (`core/mcp_write.py`, F-028): `add_decision`, `add_source`, `update_action`, `approval_status`, with the queue of calls waiting for the owner; agents group (`core/mcp_agents.py`): `ask`, `run_agent`, `run_routine`, `agent_status`, `agent_<name>`, each a turn on an `mcp-…` thread of the session `fathom serve` holds (its `turner`), the thread marked as outside text first; prompts `daily-brief`, `meeting-prep`, `initiative-review` |
| Core | `src/fathom/core/` | All logic; the interfaces never write the vault themselves |
| Built-in resources | `src/fathom/resources/` | Agents, skills, routines, orchestrator prompt, default config, vault template |

## 2. Data flow of one chat turn

The same path serves the CLI, the web UI and scheduled routines. Only one turn writes the vault at a time.

```mermaid
sequenceDiagram
  autonumber
  participant C as Web UI / CLI / routine
  participant S as FathomSession
  participant O as Orchestrator (Deep Agents on LangGraph)
  participant A as Subagent
  participant M as Approval middleware
  participant T as Tools (files, vault, MCP hub, http)
  participant V as Vault (git)
  participant I as Search index

  C->>S: send(thread, text)
  S->>S: take the turn lock and the vault lock
  S->>O: run the graph (checkpointed in state.sqlite)
  O-->>C: step events streamed (SSE in the web UI)
  O->>A: task tool: delegate
  A->>M: tool call
  M->>M: settings guard (deny), policy, MCP tool setting: allow, ask or deny
  M->>M: outside-content floor: thread marked and call acts outside → ask
  alt ask
    M-->>S: interrupt (pending approval or question)
    S->>V: commit partial work as "(paused)"
    S-->>C: waiting for you
    C->>S: resume(approve, edit, reject + comment)
  end
  M->>T: run the tool (results masked by redaction)
  M->>M: an outside tool or a read of raw/, sources/, inbox.md marks the thread (state.sqlite)
  T->>V: write pages (raw/ is never written by file tools)
  A-->>O: result
  O-->>S: final reply
  S->>V: refresh generated files and blocks
  S->>V: one git commit for the turn
  S->>I: sync the search index
  S-->>C: reply, commit id, warnings
```

Every chat-model call goes through the usage meter, which records tokens and cost in `usage.sqlite` and refuses the call once the month's budget is spent. Before each call, the `TokenLimits` middleware (`limits.py`, on every agent) checks the request, agent and model limits and pauses the turn with a `limit` interrupt when one is reached ([F-052](../features/F-052-token-limits.md)).

## 3. Storage

Two folders. The vault is your knowledge and is a git repository. The Fathom home is the configuration and the machine state.

```mermaid
flowchart LR
  subgraph V["Vault (git repository, e.g. ~/Knowledge)"]
    direction TB
    raw["raw/<br/>docs/ meetings/ imports/ ...<br/>immutable sources"]
    wiki["wiki/<br/>people/ orgs/ meetings/ initiatives/<br/>platforms/ communities/ concepts/ sources/ systems/<br/>analyses/ digests/<br/>index.md log.md overview.md<br/>actions.md attention.md"]
    gfiles["graph/<br/>graph.json network.html"]
    agentsmd["AGENTS.md<br/>the wiki's conventions"]
    index[".index/index.sqlite<br/>(not committed, rebuildable)"]
  end

  subgraph H["Fathom home (~/.fathom or FATHOM_HOME)"]
    direction TB
    cfg["config.yaml · approvals.yaml · mcp.json · mcp_tools.json · evals.yaml<br/>owner only: agents are denied"]
    sec[".env (0600, write-only from the UI)"]
    own["agents/ · routines/<br/>your own agents and routines"]
    db["state.sqlite<br/>checkpoints, owner answers and notes,<br/>outside-content marks per thread"]
    usage["usage.sqlite"]
    tok["web_token · mcp_token (0600)"]
    logs["routines.log · backup.log · agenda/<br/>inbox-state.json · notify-state.json · prep-state.json · imports.json · drafts/ · evals/<br/>audit.jsonl · turns.jsonl (0600)"]
  end

  remote[("Private git remote<br/>backup target")]
  V -->|"fathom backup run<br/>(never force-push)"| remote
```

Rules that hold everywhere: the vault is committed once per turn under a file lock; `raw/` is never edited by agents; generated blocks sit between `<!-- name:start -->` and `<!-- name:end -->` markers and everything outside them belongs to the owner; secret values never reach the model, the UI or the logs. See [vault format](vault-format.md) and [security](security.md).

## 4. Agents

The orchestrator talks to you and delegates through Deep Agents' `task` tool. Each built-in agent is a folder in `src/fathom/resources/agents/` with `agent.yaml` (model, tools, skills) and `prompt.md`. Your own agents in `~/.fathom/agents/` are added the same way, and a built-in can be overridden by a copy of your own.

```mermaid
flowchart TB
  you(["You, or a routine"]) --> orch["Orchestrator<br/>resources/orchestrator.md<br/>ask_user, search, graph"]
  orch -->|task| lib["librarian<br/>ingest, lint, sources"]
  orch -->|task| meet["meetings<br/>notes from captures"]
  orch -->|task| act["actions<br/>tasks"]
  orch -->|task| ini["initiatives<br/>status pages"]
  orch -->|task| pla["platforms<br/>status pages"]
  orch -->|task| com["communities<br/>guilds, forums"]
  orch -->|task| con["contacts<br/>people and orgs"]
  orch -->|task| ibx["inbox-calendar<br/>email, calendar, notes"]
  orch -->|task| corp["corp-systems<br/>internal APIs, portals"]
  orch -->|task| custom["your own agents<br/>~/.fathom/agents/name/"]

  skills[["Skills · resources/skills/<br/>page-conventions, ingest, lint, query,<br/>meeting-notes, initiative-page, platform-page,<br/>community-page"]]
  lib -.-> skills
  meet -.-> skills
  ini -.-> skills
  pla -.-> skills
  com -.-> skills
  con -.-> skills

  ibx -->|"mcp:mail, mcp:calendar"| hub["MCP hub"]
  corp -->|"system:*"| gate["Systems limit gate"]
```

| Agent | Tool groups |
|---|---|
| librarian | files, search, save_source, lint, contacts |
| meetings | files, search, meetings, actions, contacts |
| actions | files, search, actions |
| initiatives | files, search, actions, portfolio, graph |
| platforms | files, search, actions, portfolio, graph, contacts |
| communities | files, search, actions, portfolio, graph, contacts |
| contacts | files, search, contacts |
| inbox-calendar | files, search, save_source, actions, portfolio, notes, drafts, mcp:mail, mcp:calendar |
| corp-systems | files, search, save_source, systems, system:* |

Every tool call of every agent goes through the approval middleware. See the [agent contract](agent-contract.md) and [adding an agent](../process/adding-an-agent.md).

## 5. Routines and scheduled jobs

`fathom serve` runs the web UI and an in-process APScheduler. Routines are markdown files (`resources/routines/`, plus your own in `~/.fathom/routines/`) that the orchestrator runs as a turn. Schedules are standard cron (`core/cron.py`).

```mermaid
flowchart LR
  serve["fathom serve<br/>one process"] --> webui["Web UI + API<br/>127.0.0.1:8765, this computer only"]
  serve --> mcphttp["/mcp<br/>(if mcp_server.http)"]
  serve --> aps["APScheduler"]

  aps -->|"routines executor,<br/>one at a time"| r1["daily-brief<br/>0 7 * * 1-5<br/>refreshes today's agenda first"]
  aps --> r2["weekly-review<br/>0 16 * * 5"]
  aps --> r3["inbox, your routines<br/>(when scheduled)"]
  aps --> wfs["workflows on a timer<br/>(workflow_schedules: in config)"]
  aps --> dg["fathom:digest<br/>weekly what-changed page<br/>(digest: in config, no model)"]
  aps -->|"own executor"| bk["fathom:backup<br/>push vault to git remote<br/>(backup: in config)"]
  aps -->|"own executor,<br/>every minute"| pp["fathom:prep<br/>a notice before each meeting<br/>(prep: in config, no model)"]
  pp --> notify
  aps --> mc["fathom:mail-capture<br/>tagged mails from safe senders<br/>into wiki/inbox.md<br/>(mail_capture: in config, no model)"]
  mc -->|"list-mail-messages"| hubm["MCP hub → mail server"]

  r1 & r2 & r3 & wfs --> sess["FathomSession turn"]
  sess --> log["routines.log"]
  sess -->|"waits for you or fails"| notify["notify.py<br/>ntfy, Slack or Gotify notice,<br/>deduped in notify-state.json"]
  sess --> attn["wiki/attention.md + bell"]
```

Settings → Schedules changes a schedule and the scheduler picks it up without a restart; a workflow's schedules change on its card in Settings → Workflows. `fathom run <routine>` runs one by hand.

## 6. Integrations

```mermaid
flowchart LR
  subgraph F["Fathom"]
    core["Core"]
    mcpsrv["MCP server"]
  end

  core -->|"model profiles<br/>(any LangChain provider or<br/>OpenAI-compatible endpoint)"| llm["Chat and embedding models"]
  core -->|"MCP hub, mcp.json"| mail["Mail and calendar MCP"]
  plug["Plugins<br/>resources/plugins/"] -->|"agents and rules for your servers"| core
  conn["Connections<br/>config.yaml"] -->|"which server and tools<br/>do each job"| core
  core -->|"MCP hub"| mcp1["Your MCP servers<br/>mail, calendar, chat"]
  core -->|"MCP hub"| mcp2["Your MCP servers<br/>issue tracker, team wiki"]
  core -->|"MCP hub"| cdt["Chrome DevTools MCP<br/>internal portals"]
  core -->|"MCP hub"| cmcp["Corporate MCP servers"]
  core -->|"http_request, httpx,<br/>redirects off"| api["Internal HTTP APIs<br/>wiki/systems/ pages"]
  core -.->|"agent runs, only if turned on<br/>(secrets masked)"| lsm["LangSmith<br/>(monitoring)"]
  core -->|"git push"| gitr["Private git remote<br/>(backup)"]
  core -->|"notify:"| notif["Notices<br/>ntfy, Slack, Gotify"]
  imp["Obsidian vault, Notion export,<br/>Markdown folder"] -->|"fathom import notes"| core
  clients["Claude Desktop, Claude Code, IDEs"] -->|"stdio or HTTP + mcp_token"| mcpsrv
```

Secrets for all of these live in `~/.fathom/.env` and are referenced by name in `config.yaml`, `mcp.json` and system pages. See [configuration](configuration.md).

## 7. CI and deployment

```mermaid
flowchart LR
  hand["Started by hand<br/>Actions → CI → Run workflow"] --> ci{"GitHub Actions<br/>.github/workflows/ci.yml"}
  ci --> py["Lint and tests (Python 3.11)<br/>uv sync --locked · ruff check (with security rules S) · pyright · pytest -n auto<br/>offline; live -m llm tests deselected"]
  ci --> aud["Known vulnerabilities<br/>pip-audit on uv.lock · npm audit (high+)"]
  ci --> wb["Build web UI<br/>npm ci · npm run build · Vitest"]
  ci --> e2e["Web UI end to end<br/>Playwright on fathom serve<br/>with a fathom demo vault, no model"]
  ci --> img["Docker image builds<br/>docker build · fathom --version<br/>web app and tzdata inside · fathom doctor"]
  push["Push to main<br/>or a pull request"] --> dco["DCO check<br/>every commit signed off"]
  bot["Dependabot<br/>weekly: uv, npm · monthly: actions, Docker"] -.->|opens PRs| push
  py & wb & e2e & img & aud & dco --> merge["Squash merge to main"]

  merge --> local["Run locally<br/>uv run fathom serve"]
  merge --> docker["Docker<br/>Dockerfile + compose.yaml<br/>vault and home as bind mounts"]
```

CI runs only when started by hand, not on a push or a pull request. It builds the Docker image but never runs `fathom serve` in it. Dependabot (`.github/dependabot.yml`) opens grouped update PRs. CodeQL is not used: GitHub offers it free only on public repositories, so ruff's flake8-bandit rules (`S`) and the dependency audit take its place; a safe finding carries `# noqa: S… (reason)`. The live-model tests have not been run yet: `fathom first-run` walks the owner through them ([F-033](../features/F-033-setup-check.md), [roadmap](../product/roadmap.md)).
