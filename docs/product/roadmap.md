# Roadmap

This is the single list of features. **Add new features here first** (see [adding a feature](../process/adding-a-feature.md)).

**Status values:**
- `Idea`: noted, not specified
- `Draft`: the spec is being written
- `Ready`: the spec is approved and can be built
- `In progress`
- `Shipped`
- `Dropped`

## Phase 1: Core, agents and CLI

| ID | Feature | Status | Depends on |
|---|---|---|---|
| [F-001](../features/F-001-knowledge-wiki.md) | Knowledge wiki (ingest, query, lint) | In progress | none |
| [F-002](../features/F-002-agent-platform.md) | Agent platform and extensibility | In progress | none |
| [F-013](../features/F-013-approval-policy.md) | Owner-defined approval policy | In progress (Phase 1 part, Settings → Approvals, one setting per MCP tool and human-only settings shipped; MCP agent tools open) | F-002 |
| [F-014](../features/F-014-configuration.md) | Configuration (models, MCP servers, secrets) | Shipped | none |
| [F-010](../features/F-010-vector-search.md) | Vector and hybrid search | Shipped | F-001, F-014 |
| [F-003](../features/F-003-live-meeting-capture.md) | Live meeting capture and notes | In progress | F-001, F-002, F-005 |
| [F-004](../features/F-004-action-items.md) | Action items (attention list) | In progress | F-001 |
| [F-005](../features/F-005-contacts-network.md) | Contacts and network | Shipped | F-001 |
| [F-006](../features/F-006-initiatives-platforms.md) | Initiatives and platforms | In progress | F-001, F-004 |
| [F-007](../features/F-007-email-calendar.md) | Email and calendar | Shipped (live check open) | F-013, F-014 |
| [F-008](../features/F-008-corporate-systems.md) | Corporate systems (API and web) | Shipped (live check open) | F-013, F-014 |
| [F-009](../features/F-009-network-graph.md) | Network graph and diagrams | Shipped | F-001 |
| [F-015](../features/F-015-cli-and-routines.md) | CLI and routines | Shipped (Docker live check open) | F-002 |

## Phase 2: Interfaces

| ID | Feature | Status | Depends on |
|---|---|---|---|
| [F-011](../features/F-011-web-ui.md) | Web UI | Shipped (agent Test and rich editors open) | Phase 1 |
| [F-017](../features/F-017-notes-import.md) | Import an existing notes archive | Shipped | F-001, F-011 |
| [F-018](../features/F-018-weekly-digest.md) | Weekly "what changed" digest | Shipped | F-004, F-006, F-011 |
| [F-019](../features/F-019-integration-plugins.md) | Integrations: connections (which MCP server does which job, any platform) and plugins (agents for your tools) | Shipped (live check open) | F-002, F-007, F-013, F-014 |
| [F-020](../features/F-020-received-files.md) | Files received about initiatives and platforms | Shipped (live check open) | F-001, F-006, F-010, F-011, F-019 |
| [F-021](../features/F-021-worklog.md) | Worklog | Shipped | F-001, F-005, F-006, F-011, F-012 |
| [F-022](../features/F-022-easy-agents.md) | Easy agents: describe, review, create; import and export | Shipped | F-002, F-011, F-013, F-015, F-019 |
| [F-023](../features/F-023-communities.md) | Communities (guilds, communities of practice, forums) | Shipped | F-001, F-003, F-004, F-006, F-020, F-021 |
| [F-012](../features/F-012-mcp-server.md) | Fathom as an MCP server | Shipped (read, capture, write and agents groups, prompts; stdio and HTTP) | F-001, F-010, F-013 |

## Phase 3: Second brain

From research on agent memory and Karpathy's LLM Wiki.

| ID | Feature | Status | Depends on |
|---|---|---|---|
| [F-024](../features/F-024-wiki-health.md) | Wiki health and evaluation | Shipped (live evaluation open) | F-001, F-010, F-011, F-015 |
| [F-025](../features/F-025-claims.md) | Facts with provenance and time | Shipped | F-001, F-024 |
| [F-026](../features/F-026-code-sources.md) | Repositories as sources (code plugin) | Shipped (live check open) | F-006, F-019, F-024 |
| [F-027](../features/F-027-code-analysis.md) | Functional and technical analysis of code | Shipped (live check open) | F-026, F-019 |
| [F-028](../features/F-028-mcp-write.md) | Coding agents file back (MCP write group) | Shipped (live check open) | F-012, F-013 |
| [F-029](../features/F-029-gardener.md) | Gardener: nightly consolidation and schema proposals | Shipped (live check open) | F-024, F-025, F-015 |
| [F-030](../features/F-030-themes.md) | Themes from graph communities | Shipped (live check open) | F-009, F-024, F-015 |
| [F-031](../features/F-031-graph-time-search.md) | Graph- and time-aware search | Shipped (live check open) | F-010, F-009, F-024, F-025 |
| [F-032](../features/F-032-intake-forgetting.md) | Wider intake and forgetting | Shipped (live check open) | F-001, F-020, F-029, F-031 |

## Phase 4: Real use

Prove Fathom works for real before more features are added, then the features of everyday use.

| ID | Feature | Status | Depends on |
|---|---|---|---|
| [F-033](../features/F-033-setup-check.md) | Setup check (`fathom doctor`) and guided first run (`fathom first-run`); Docker build in CI | Shipped (live check open) | F-014, F-015, F-011, F-013 |
| [F-034](../features/F-034-dummy-mode.md) | Dummy mode: `--dummy` or `FATHOM_DUMMY=1` runs with placeholder replies, no model and no MCP server; `call <tool> {json}` triggers a tool | Shipped | F-011, F-013, F-015, F-033 |
| [F-035](../features/F-035-login-service.md) | Login service: `fathom service install` runs `fathom serve` at login (launchd on macOS, systemd on Linux) and restarts it after a crash | Shipped (live check open) | F-015, F-011, F-033 |
| [F-036](../features/F-036-offline-capture.md) | Offline capture on the phone | Withdrawn: the web server answers only the computer Fathom runs on ([ADR-0017](../decisions/0017-local-only-web-server.md)) | F-011, F-018, F-021 |
| [F-037](../features/F-037-mail-capture.md) | Capture from email: a mail from a safe sender with `[fathom]` in its subject becomes a to-do, note, idea or worklog line, with no model; any mail MCP server | Shipped (live check open) | F-018, F-019, F-021 |
| [F-040](../features/F-040-typed-subject-tags.md) | Typed subject tags: `[fathom task]`, `[fathom idea]`, `[fathom note]`, `[fathom log]` pick the kind of an emailed capture straight from the tag; the plain `[fathom]` tag and the prefixes keep working | Shipped | F-037 |
| [F-052](../features/F-052-token-limits.md) | Token limits and running costs: what each agent costs, limits per request and per agent, a monthly cap per model; at a limit Fathom asks before it goes on or uses another model | Shipped | F-002, F-013, F-014 |
| [F-051](../features/F-051-monitoring.md) | Monitoring: see every agent run step by step in LangSmith, off until turned on in Settings → Monitoring, secrets masked, with or without the text | Shipped (live check open) | F-002, F-014 |
| [F-050](../features/F-050-own-naming-styles.md) | Your own naming styles: change the words the screens use in Settings → Appearance, share them as a file; the worklog understands them | Shipped | F-011, F-021 |
| [F-049](../features/F-049-status-publish.md) | Publish a status page to your team's wiki: a status report (status, goal, milestones, Status, Scope, Decision log) previewed on the dashboard and sent with **Publish**; creates then updates the page | Shipped | F-006, F-019, F-046 |
| [F-048](../features/F-048-issue-todos.md) | Two-way issue to-dos: a to-do with `🎫 ABC-123` (`issue ABC-123` in capture) is ticked when the issue is done; ticking it offers **Move to done** in Waiting for you | Shipped | F-004, F-019 |
| [F-038](../features/F-038-calendar-capture.md) | Calendar capture from email: `[fathom event] Lunch with Ana friday 12:30 for 1h` waits in Waiting for you with its day and time; **Add to calendar** creates it through any calendar MCP server | Shipped | F-037, F-039, F-040 |
| [F-041](../features/F-041-mail-attachments.md) | Attachments from captured mails: a captured mail's files (allowed types, up to a size limit) are kept as received files and linked from the capture with 📎; held outside the vault while the capture waits for review | Shipped | F-020, F-037, F-039 |
| [F-047](../features/F-047-one-on-ones.md) | 1:1 pages: for each person met twice or more in 60 days (or flagged), their open to-dos, yours for them, last meetings and open questions, and an agenda led by your `## Next 1:1` points; People and `fathom one-on-one` | Shipped | F-004, F-018 |
| [F-046](../features/F-046-decision-log.md) | Decision log: every decision from meetings (`## Decisions`) and from `wiki/decisions.md` (`decision: …` in capture, mail, CLI, MCP), in a generated Decision log on each initiative, platform and community page, on Progress, and `fathom decisions` | Shipped | F-006, F-023, F-040 |
| [F-045](../features/F-045-agent-dry-run.md) | Agent dry run: an agent's turn where only built-in vault reads run and every other call is listed with what a real run would do (run, ask, block); Settings → Agents, `fathom dry-run` | Shipped (live check open) | F-013, F-044 |
| [F-039](../features/F-039-capture-review.md) | Review queue for captures: with **Review captures first** on, mailed captures wait in Waiting for you to be accepted, edited or rejected before they are filed; off by default | Shipped | F-037, F-040 |

## Later / ideas

| ID | Feature | Status | Notes |
|---|---|---|---|
| F-016 | Meeting audio recording and speaker separation | Idea | Option C in F-003; requires consent from everyone recorded |
| [F-044](../features/F-044-outside-content-guard.md) | Outside-content guard: once a conversation reads outside content (MCP servers, systems, clipped pages, received files, the capture inbox), anything that sends or changes things outside the vault asks, even when set to Run; the clipper pins the address it checked (DNS rebinding) | Shipped | F-013, F-032, F-037 |
| [F-042](../features/F-042-remote-agents-a2a.md) | Remote agents over the Agent2Agent (A2A) protocol: Fathom's agents can hand a task to an agent running elsewhere, next to its own local agents. Calls go out only; Fathom still answers only the computer it runs on (ADR-0017) | Shipped (live check open) | Only agents the owner lists, each with Run / Ask me / Block (unset asks); a remote agent's reply is outside content; a workflow step can be a remote agent. |
| [F-043](../features/F-043-agent-workflows.md) | Agent workflows as a graph: the owner draws chains of agents (one agent's output feeds the next, with branches and approval stops), run locally on LangGraph | Shipped (live check open) | Settings → Workflows and `fathom workflow`; built by chat or drawn, every version kept, run by hand or on a schedule; each agent step is a turn under the owner's approvals, the guard carries over between steps, dry run per step. Remote agents (F-042) become steps in it. |
| *next* | *your next idea* | Idea | Copy [the template](../features/_template.md) |

**Progress note:** plan 1A (foundation) is done. It delivers config, secrets and model profiles, the vault and git, the approval policy and its enforcement, the agent registry with the librarian, the session runner, and the `fathom` CLI (`init`, `chat`, `ingest`, `ask`, `lint`, `agents`, `new-agent`, `approvals`, `config`, `secret`). F-001 stays In progress until vector search (plan 1B) and the live contradiction check. F-013 still needs the MCP-server part (Phase 2). F-015 still needs routines and the remaining commands.

**Progress note (plan 1B):** plan 1B (knowledge) is done. It adds hybrid search (`fathom search`, `fathom reindex`, SQLite with sqlite-vec), the network graph (`fathom graph`), action items (`fathom actions`), initiatives and platforms (`fathom initiatives`, `fathom initiative`, `fathom platforms`, `fathom platform`), contacts (`fathom people`), live meeting capture (`fathom meeting start|resume|list|review`) and the `meetings`, `actions`, `contacts`, `initiatives` and `platforms` agents. Generated files and blocks refresh after every session. Still open: F-004's web UI (Phase 2), F-003's `--event` (plan 1C, needs F-007), F-006's weekly review per initiative and platform (plan 1C) and F-006's decisions criterion (decisions are agent prose with no automatic check). The live checks (`-m llm`, `FATHOM_LIVE=1`) are the owner's to run.

**Progress note (plan 1C):** plan 1C (the outside world) is done, offline. With it, **Phase 1 is complete, except the items that need the owner's live smoke test** (below). It adds the Docker image and `compose.yaml` ([ADR-0012](../decisions/0012-docker-deployment.md)), MCP servers from `mcp.json` with `${NAME}` secrets and `fathom mcp-servers test`, source-aware approvals with comments and `fathom approvals tools`, owner answers and working notes, the `inbox-calendar` agent (triage, `fathom prep`, `fathom meeting start --event`), corporate systems (`fathom systems add|list`, `http_request`, web systems through Chrome DevTools, the `corp-systems` agent), routine files with `fathom run` and `fathom routines list`, the scheduled inbox (one thread per email, `wiki/attention.md`) and `fathom serve`. The offline acceptance tests are in `tests/test_acceptance_phase1c.py`. Still open: the web UI and MCP-server parts of F-013, F-014 and F-015 (Phase 2), and the live checks:

**Progress note (Phase 2, 2026-12-10):** the web UI (F-011) covers every Phase 1 feature: streamed chat with Stop, Meetings, To-dos, Notes with search (Ctrl+K), People, the graph, Progress dashboards, History (what changed this week, diffs and undo), Waiting for you with browser notifications, and Settings (agents, made from a sentence or a template, imported, exported or duplicated, keys and models, MCP servers, approvals, systems, schedules with vault backup, usage and a monthly budget, notes import, appearance). Fathom is an MCP server for other tools (F-012, read tools). Also new: model cost tracking, scheduled vault backup to a git remote, notices when a routine waits or fails, importing an Obsidian, Notion or Markdown archive (F-017), and the weekly digest. CI runs the Python tests, the web app's tests and browser checks on a demo vault. Still open: the MCP server's write and agent tools, a few web UI parts (see F-011), and every owner live check below.

**Owner live checks (they need a real machine, keys and accounts):** some tests with a live model have been done, not extensive ones; which of these checks they covered is not recorded, so all stay listed. Start with `fathom first-run` ([F-033](../features/F-033-setup-check.md)): it runs `fathom doctor`, then checks 1, 2, 3 (the build) and 5 one step at a time, asking before each, and keeps the results in `first-run.json`. CI now builds the Docker image on every pull request; `docker compose up` and the `TZ` check stay with the owner.
1. A smoke test with a real API key: `fathom chat`, `fathom run daily-brief` and `fathom run inbox` against a real model.
2. The [live checks](../process/live-checks.md): `uv run python tests/live` (13 checks on a made-up vault, which also cover the demo parts of checks 1, 5, 6, 7 and 16), and `uv run pytest -m llm` with `FATHOM_LIVE=1` for `test_live_chrome_devtools_session` in `tests/test_acceptance_phase1c.py`.
3. `docker compose build`, `docker compose run --rm fathom --help`, and `docker compose up -d` running `fathom serve` (the image has never been built), including a `TZ` other than UTC: `docker compose run -e TZ=Europe/Lisbon fathom serve` must schedule in Lisbon time (the image installs `tzdata` for this).
4. `chrome-devtools-mcp`: its tool names against `WEB_NAV_TOOLS`, `WEB_READ_TOOLS` and `WEB_ACTION_TOOLS`, the format of its `list_pages` output (the selected page's URL), and its `take_snapshot` line format against `safe_actions` matching. A mismatch fails closed (more prompts), but would make web systems ask for everything. Also how to reach Chrome on the host from Docker ([ADR-0012](../decisions/0012-docker-deployment.md)).
5. With a real model: the orchestrator hands the inbox prompt to `inbox-calendar`, and the per-email turns ask, file and learn as the scripted tests do.
6. `fathom eval --demo` on the demo vault, then `fathom eval` with the owner's own questions on the real vault (F-024).
7. `fathom code add` one real repository with `--platform`, `fathom code sync`, then `fathom plugins enable code` and `fathom code sync --full --explain` (F-026).
8. For one platform with its real issue tracker and team wiki (through the `work-tracker` plugin): its design pages and work items in the wiki, then `fathom code analyse` and the Code card on the platform dashboard; check the work items with no commit and the undocumented operations are real (F-027).
9. Add `write` to `mcp_server.expose`, connect Claude Code in a real repository to Fathom, have it file a decision with `add_decision`, approve it in Waiting for you, and check `approval_status` in Claude Code (F-028).
10. Leave `fathom serve` running for a week on the real vault and answer the gardener's nightly sets in Waiting for you; check `wiki/index.md` and `AGENTS.md` read right afterwards (F-029).
11. `fathom themes` on the real vault: the themes read as your real threads of work; then `fathom themes --write` and the Themes list in Connections (F-030).
12. A week of real questions in chat on the real vault: results that belong together come first, `recent` and `since`/`until` answer "latest" and period questions; tune `search.graph_weight` if needed (F-031).
13. Clip a few real articles (and an intranet page with `clip.allow_private`), ingest a real whiteboard photo with the real model, export a page's slides with Marp, and review a month of the gardener's archive proposals (F-032).
14. With your real MCP servers (mail, calendar, chat, issues, wiki): press **Test** on each in Settings → MCP servers, check that every tool they offer is listed, apply **Use suggestions** and review the result tool by tool; after a server update, check that changed tools show *changed, asks* (F-013, ADR-0016).
15. Email capture: mail yourself `[fathom] …` from a safe sender and run `fathom capture-mail --dry-run` ([F-037](../features/F-037-mail-capture.md)).
16. A dry run of a real agent with a real model: Settings → Agents → **Dry run** (or `fathom dry-run --agent inbox "…"`); every call except vault reads shows as listed, not done, and nothing is sent ([F-045](../features/F-045-agent-dry-run.md)).
17. Monitoring in a real LangSmith account: Settings → Monitoring, **Test the key**, turn it on, send one chat message and find the run in the project `fathom`; then once with **Steps only, no text** ([F-051](../features/F-051-monitoring.md)).


## Suggested build order inside Phase 1

F-014 → F-002 → F-013 → F-001 → F-010 → F-005 → F-004 → F-003 → F-006 → F-009 → F-007 → F-008 → F-015

This order builds the foundations first: config, then agents, then approvals, then the wiki. After that it adds the features that make knowledge: meetings rely on contacts and actions. The features that touch external systems come last.
