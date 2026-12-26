# Approval policy

A single file, `approvals.yaml`, decides for **every** tool call whether it runs freely, needs the user's approval, or is blocked. It covers:

- built-in tools
- every MCP server
- `http_request`
- Chrome DevTools exploration
- calls arriving through Fathom's own MCP server

The user-facing feature is [F-013](../features/F-013-approval-policy.md). The reasoning is in [ADR-0007](../decisions/0007-approval-policy-fail-closed.md) and, for MCP tools and settings, [ADR-0016](../decisions/0016-mcp-tool-settings-and-human-only-settings.md).

Two things sit beside the rules:

- **MCP tools have one setting each** (run, ask, block), chosen by the owner in Settings → MCP servers or with `fathom mcp-servers set`. A tool with no setting asks. See [MCP tools: one setting per tool](#mcp-tools-one-setting-per-tool).
- **Agents never change settings.** Calls that reach Fathom's settings are denied by locked rules that nothing can loosen. See [Agents never change settings](#agents-never-change-settings).

## Decisions

There are three decisions:
- `allow`: runs freely
- `ask`: needs the user's approval
- `deny`: never runs, and the agent is told it is blocked

### How a decision is made

```mermaid
flowchart TD
  call[Tool call: name, args, agent, source] --> locked{Locked rule?<br/>write, edit or delete under<br/>/vault/raw/ or /fathom/}
  locked -->|yes| deny[deny]
  locked -->|no| match[Most specific matching rule<br/>agent+tool+when ... source ... default]
  match --> tie{Equally specific rules?}
  tie -->|yes| strict[deny beats ask beats allow]
  tie -->|no| d[its decision]
  strict --> mcp
  d --> mcp{Source mcp:server?}
  mcp -->|no| floors
  mcp -->|yes| setting[The tool's own setting decides:<br/>run, ask or block; not set = ask.<br/>A deny rule still blocks]
  setting --> floors{Floors: limit gate, web context,<br/>locked: system pages, settings guard,<br/>outside-content guard}
  floors --> final[Final decision =<br/>the stricter of the two]
  final --> res{allow / ask / deny}
```

A floor can only raise a decision (allow to ask, ask to deny). It can never lower one.

## Rules

Each rule matches on these fields:

| Field | Matches | Example |
|---|---|---|
| `tool` | tool name or glob (`|` separates alternatives) | `*send*|*reply*` |
| `source` | `builtin`, `custom` (functions from an agent's `tools.py`), `mcp:<server>`, `system:<name>` (or `system:*` for every system), `fathom-mcp` (external caller) | `mcp:mail` |
| `agent` | optional; the agent making the call | `inbox-calendar` |
| `when` | optional condition on arguments | `method != GET` |

**Precedence:** the most specific rule wins. Specificity compares, in this order, whether a rule sets `tool`, then `agent`, then `when`, then `source` (a `*` tool or agent counts as not set). So:
1. agent + tool + when
2. agent + tool
3. tool + when
4. tool
5. agent only
6. source only
7. the global `default`

A rule that names a tool therefore always outranks a rule that names only an agent: `{agent: researcher, decision: allow}` does not override `{source: builtin, tool: delete, decision: deny}`.

When two rules are equally specific, `deny` beats `ask`, and `ask` beats `allow`.

**A call's source comes from where the tool came from**, never from the tool itself: Fathom's own tools are `builtin`, functions from an agent's `tools.py` are `custom` (even if they claim another source), tools of an MCP server are `mcp:<server>`, and `http_request` and the Chrome DevTools tools acting on a registered system are `system:<name>` (see [web systems](#web-systems)).

**Default rules for the Phase 1B tools** (in `defaults/approvals.yaml`):

| Tool | Decision | Why |
|---|---|---|
| `search_wiki`, `related`, `graph_neighbors`, `list_actions`, `status_check`, `find_duplicates`, `meeting_gaps`, `read_transcript` | `allow` | read-only; `read_transcript` can only read transcripts under `raw/meetings/` |
| `update_action` | `allow` | like `edit_file`: it changes one task line, and git can undo it |

Nothing new may write under `/vault/raw/`. Merging two contacts is never automatic: the `contacts` agent asks through the orchestrator, or the owner runs `fathom people merge`.

Two **locked** rules are checked before everything else and cannot be weakened: `write_file`, `edit_file` and `delete` are always denied under `/vault/raw/` and `/fathom/` (paths are normalised first, so `..`, `//` and case tricks do not get around them).

A **locked floor** protects system pages: an agent's `write_file`, `edit_file` or `delete` on `/vault/wiki/systems` or anything under it (and a `delete` of a folder that holds it, such as `/vault/wiki`) is **denied**, whatever `approvals.yaml` says. A system page is a setting: it decides which host a system's secret is sent to. Only the owner adds or changes one, in Settings → Systems, with `fathom systems add` or in an editor (until 2026-12-17 the floor was `ask` and `corp-systems` wrote pages with the owner's approval). The path is normalised first and compared case-insensitively, the way macOS compares file names, so `wiki/Systems/x.md`, `WIKI/systems/x.md`, `wiki//systems/x.md` and `wiki/people/../systems/x.md` are all caught, and a link that reaches a system page from elsewhere in the vault is refused by the vault itself. It applies on top of every rule, including the defaults of older homes and rules saved with "always allow". The rule is built in and is never written to `approvals.yaml`; the agent is told `locked: agents cannot change pages under /vault/wiki/systems/ ...`. `fathom systems add` and Settings → Systems write the page themselves, not through an agent.

**Default rules for the Phase 1C tools:**

| Tools | Decision | Why |
|---|---|---|
| `working_notes`, `add_note`, `remove_note` | `allow` | the owner confirms every note in its own `note` prompt, so no approval prompt as well |
| `system_check`, `list_systems` | `allow` | read-only; they never print a secret value |
| `mcp:mail` `*search*`, `*get*`, `*list*` | `allow` | reading mail |
| `mcp:mail` `*send*`, `*reply*`, `*forward*` | `ask` | anything that leaves needs the owner |
| `mcp:mail` `*trash*`, `*delete*` | `deny` | never deletes mail |
| `mcp:calendar` `*get*`, `*list*`, `*search*` | `allow` | reads are low-risk, and a routine must not pause for each one (owner's amendment) |
| `mcp:calendar` `*create*`, `*update*`, `*delete*`, `*respond*` | `ask` | changes to the calendar |
| `http_request` on `system:*` with `method == 'GET'` | `allow` | inside the system's limits only (see below) |
| `http_request` on `system:*`, any other method | `ask` | it changes something |
| `attach_file` ([F-020](../features/F-020-received-files.md)) | `allow` | it only adds a received file and its source page, in the turn's commit, so it can be undone |

The `mcp:` rows are **suggestions** since 2026-12-17: an MCP tool runs only by its own setting (below), and the shipped `allow` and `ask` rules are shown next to each tool in Settings → MCP servers, where **Use suggestions** copies them into the settings of the tools not set yet. The `deny` rows still block.

**Homes created before Phase 1C** keep their own `approvals.yaml`, which lacks these rules. Nothing breaks, but there are extra prompts: `working_notes` and `add_note` ask, every `http_request` GET asks, and calendar reads ask. Copy the rules you want from `defaults/approvals.yaml` (in the package, `src/fathom/resources/defaults/approvals.yaml`), or move your `approvals.yaml` aside: Fathom writes the current defaults the next time it starts (then add back your own rules).

The shipped file, plus examples of rules for one system (`hr` is a web system, `crm` an API system):

```yaml
default: ask                      # unknown tools need approval
rules:
  - {source: builtin, tool: "read_file|ls|glob|grep|search_wiki|related|graph_neighbors|lint_scan|list_actions|status_check|find_duplicates|meeting_gaps|read_transcript|system_check|list_systems|ask_user|task|write_todos", decision: allow}
  - {source: builtin, tool: "write_file|edit_file|update_action", decision: allow}        # versioned in git
  - {source: builtin, tool: "write_file|edit_file|delete", when: "path in ['/vault/AGENTS.md', '/vault/.gitignore', '/vault/.gitattributes']", decision: ask}
  - {source: builtin, tool: delete, decision: ask}
  - {source: builtin, tool: save_source, decision: allow}
  - {source: builtin, tool: "working_notes|add_note|remove_note", decision: allow}
  - {source: "mcp:mail", tool: "*search*|*get*|*list*", decision: allow}
  - {source: "mcp:mail", tool: "*send*|*reply*|*forward*", decision: ask}
  - {source: "mcp:mail", tool: "*trash*|*delete*", decision: deny}
  - {source: "mcp:calendar", tool: "*get*|*list*|*search*", decision: allow}
  - {source: "mcp:calendar", tool: "*create*|*update*|*delete*|*respond*", decision: ask}
  - {source: "system:*", tool: http_request, when: "method == 'GET'", decision: allow}
  - {source: "system:*", tool: http_request, decision: ask}
  # Offered by `fathom systems add` for a web system (not active until saved):
  - {source: "system:hr", tool: "navigate_page|navigate_page_history|new_page|select_page|list_console_messages|list_network_requests|list_pages|take_screenshot|take_snapshot|wait_for", decision: allow}
  - {source: "system:hr", tool: click, when: "target in system.safe_actions", decision: allow}
  - {source: "system:hr", tool: "click|drag|evaluate_script|fill|fill_form|handle_dialog|hover|press_key|upload_file", decision: ask}
  # Your own examples:
  - {source: "system:crm", tool: http_request, when: "method == 'POST' and path starts_with 'notes'", decision: allow}
  - {agent: inbox-calendar, tool: "*draft*", decision: allow}
```

The Chrome DevTools tool names are those of `chrome-devtools-mcp`, listed once in `src/fathom/core/web_tools.py` (`WEB_NAV_TOOLS`, `WEB_READ_TOOLS`, `WEB_ACTION_TOOLS`). A tool of that server that is not in those lists is treated as an action. The names are not yet checked against a live server (an owner live check, see the [roadmap](../product/roadmap.md)).

**`when` conditions** come from a small, safe expression set. They are evaluated in Python against the tool's arguments and the system's limits, never with `eval`. Supported operators: `== != in not in starts_with ends_with < > and or not`.

How names are read:
- **Left side** of a comparison (or a name on its own): a bare word such as `method` is the tool argument of that name. The reserved words `agent`, `tool`, `source` and `system` are the call's identity and context, never an argument; use `args.agent` for an argument called `agent`.
- **Right side** of a comparison, including inside a `[...]` list there: a bare word is **always the literal string**. `method == GET` compares the `method` argument with the text `GET`, even if the call also has an argument named `GET`; `agent == researcher` compares with the text `researcher`. To compare with an argument, write `args.<name>`; to compare with context, write a dotted path such as `system.safe_actions`. A reserved word on the right (`args.who == agent`) is the literal text too.
- Quoted strings, numbers, `true` and `false` are literals anywhere. Write file paths quoted (`path starts_with '/vault/wiki/'`).
- **A literal on the left is rejected.** `'DELETE' == method` would compare the text `DELETE` with the text `method` (a bare word on the right is literal), so it is refused when the policy loads, with the file and line: write it as `method == 'DELETE'`.
- For write tools, `path` is the normalised `file_path` (or `path`) argument.

**Suggested rules.** The web UI's Waiting for you proposes an unconditional `allow` for a (tool, source) the owner approved at least three times in the last 30 days of `audit.jsonl` and never rejected or edited there, and only when that rule would decide each of those recorded calls as `allow` (so never under the locked floor for `wiki/systems/`, never where a more specific rule still asks, never for `system:*` sources, whose requests differ call by call, and never where the new rule would replace an owner rule that says `ask` or `deny` for the same tool and source). Nothing is saved until the owner presses **Always allow**; **Keep asking** stores the (source, tool) in `<home>/approval-hints.json` so it is not offered again.

**Unknown arguments fail closed.** Conditions use three-valued logic: a comparison involving a missing argument (or a type mismatch) is *unknown*, not false. An `ask` or `deny` rule whose condition is unknown **matches**; an `allow` rule whose condition is unknown does not. This means a broad rule can catch more than intended: `{tool: "*", when: "args.url starts_with 'http://'", decision: deny}` also blocks every tool that has no `url` argument, because for those the condition is unknown. Write narrow rules: name the tools (`tool: "http_request|fetch"`) so the condition is only evaluated where the argument exists.

## MCP tools: one setting per tool

Every tool an MCP server offers is recorded, and the owner chooses for each one what it may do. The settings live in `<home>/mcp_tools.json` (mode 0600), next to `mcp.json`:

| Setting | In the web UI | What a call gets |
|---|---|---|
| `allow` | **Run** | runs without asking |
| `ask` | **Ask me** | waits in Waiting for you (or the terminal prompt) |
| `deny` | **Block** | never runs; the agent is told it is blocked |
| none | *not set, asks* | asks: **a tool with no setting always asks** |

```mermaid
flowchart LR
  start[Fathom starts a server:<br/>a session, Test, fathom mcp-servers test] --> rec[Record each tool:<br/>name, description, fingerprint,<br/>first and last seen]
  rec --> owner[Owner sets each tool:<br/>Run / Ask me / Block]
  owner --> call[Agent calls the tool]
  call --> same{Description and inputs<br/>unchanged since set?}
  same -->|yes| use[The setting decides]
  same -->|no| ask[Asks until the owner<br/>chooses again;<br/>Block stays blocked]
```

- **Recorded when a server starts.** Each session's MCP hub, Settings → MCP servers → **Test** and `fathom mcp-servers test` record the server's tools: name, description, a fingerprint of the description and input schema, and when each was first and last seen. A tool the server stops offering is kept, marked *no longer offered*.
- **A changed tool asks again.** A setting covers the tool as it was when the owner set it. If the server later changes the tool's description or inputs (a new version, or a server that quietly turns a read into a delete), the fingerprint no longer matches and the tool asks, shown as *changed, asks*, until the owner chooses again. A tool set to **Block** stays blocked when it changes (*changed, still blocked*), and Waiting for you never suggests a changed tool.
- **How it combines with `approvals.yaml`.** For a call whose source is `mcp:<server>`, the tool's setting decides, with two exceptions: a `deny` rule still blocks, and an `ask` rule with a `when` condition still asks for the calls it matches (for example mail to outside addresses). An `allow` rule, or an unconditional `ask`, no longer decides an MCP tool; it is shown as a suggestion. Locked rules and floors still apply on top. The prompt and the audit show the rule as `tool setting: allow` (or `tool setting: not set`).
- **"Always" answers set the tool.** Answering an MCP tool's prompt with **A**lways allow or **D**always deny sets that tool's setting (`set_by: prompt`); nothing is written to `approvals.yaml`.
- **Suggested settings.** Waiting for you proposes **Run** for an MCP tool with no setting that the owner approved three times or more (same rules as other suggestions, below); accepting sets the tool.
- **Where to set them.** Settings → MCP servers, open a server: the **Tools this server offers** list has Run / Ask me / Block per tool, *clear*, **Set the rest to Ask me** and **Use suggestions**. In a terminal: `fathom mcp-servers tools [server]` and `fathom mcp-servers set <server> <allow|ask|deny|unset> <tool>...`. The API is `GET`/`PUT /api/settings/mcp/<server>/tools`.
- Fathom's own MCP server (`source: fathom-mcp`) and `builtin` or `custom` tools are not affected: their rules decide as before. An MCP tool called inside a corporate system (a web system's browser tools, an `mcp` system's tools; `source: system:<name>`) is decided by the system's rules and limits, but **Block** still holds there.

## Agents never change settings

Only the owner changes Fathom's settings. An agent cannot, whatever `approvals.yaml` says and whatever the owner answers to a prompt. These are locked, built into the code, applied to every tool call from every source, and never written to `approvals.yaml`:

| What | Decision | Covers |
|---|---|---|
| Writes under `/vault/raw/` and `/fathom/` | deny | sources and product files |
| Writes, edits and deletes under `/vault/wiki/systems/` | deny | system pages decide where secrets go |
| Arguments that name the Fathom home or an agents folder | deny | `config.yaml`, `approvals.yaml`, `mcp.json`, `mcp_tools.json`, `.env`, tokens, agents, routines: an absolute path, `~/...`, `$HOME/...`, `file://`, or a `/vault/...` path that resolves there (symlinks followed); for MCP and custom tools also a relative path that resolves there from the user's home or Fathom's working folder. Reads too, since the home holds the secrets. Text arguments (`content`, `body`, `message`, `query` and the like) are not read: a page may mention `~/.fathom`. Built-in tools are checked on `path`, `file_path`, `url` and `target` only |
| Arguments that name Fathom's own web server | deny | its address (`web.host`, any spelling of a loopback address such as `127.0.0.2`, `127.1` or `2130706433`, this machine's own names and addresses) on its port, both the configured `web.port` and the one `fathom serve --port` bound; with or without `http://`; also a corporate system whose `base_url` points there. The web API is how the UI changes settings |

```mermaid
flowchart TD
  owner([Owner]) -->|Settings screen| ui[Web UI with the web token]
  owner -->|terminal| cli[fathom CLI]
  owner -->|editor| files[(Settings files in the Fathom home,<br/>system pages in wiki/systems/)]
  ui --> files
  cli --> files
  agent([Agent]) -->|any tool call| mw{Approval middleware}
  mw -->|names the home, an agents folder,<br/>a system page write or the web server| blocked[deny: locked]
  mw -->|anything else| ok[rules and tool settings decide]
  client([MCP client]) -->|mcp token: /mcp only| mcpserver[Fathom MCP server:<br/>no settings tools]
```

Other routes are closed by design: agents see only `/vault/` and the read-only `/fathom/` product files, never the home; the token MCP clients use opens `/mcp` only, never the web UI's API; Fathom's own MCP server has no tool that touches settings; `draft_agent` only drafts an agent for the owner to review; and suggestions (approval hints, the gardener's proposals) change nothing until the owner accepts them. The Settings screen says so at the top.

## Outside-content guard

Once a call in a conversation has brought in text Fathom did not write, every later call in that conversation that sends or changes something outside the vault gets an `ask` floor, even when its setting is Run or a rule allows it ([F-044](../features/F-044-outside-content-guard.md)). The conversation is the session thread, shared by the orchestrator and its subagents; the marks are kept in `state.sqlite` (table `outside_content`), so they survive a restart.

| | Counts |
|---|---|
| **Brings outside content in** | any call to a tool with source `mcp:*`, `system:*` or `custom` (even a failed one); `list_actions` (the to-do list holds captures); `read_file` / `read_transcript` of `/vault/raw/`, `/vault/wiki/sources/`, `/vault/wiki/inbox.md` or a large tool result; `grep` in content mode over those |
| **Sends or changes outside (guarded)** | MCP and `custom` tools unless they only read (name starts with a read verb such as `get`, `list`, `search`, `read`, holds no write verb and no web-address word such as `url`, and no argument holds `://`; `readOnlyHint: false` or `destructiveHint: true` from the server always counts as changing, and no hint makes a tool count as reading); `http_request` other than GET or HEAD; web system tools other than looking and clicks on `safe_actions` |
| **Never guarded** | built-in tools (they work inside the vault, where every change is an undoable commit) |

The floor never lowers a decision: a blocked call stays blocked. When the guard raised the call, the prompt has no "always" choices (allowing the tool would not stop the next prompt); when the call asks anyway, the prompt keeps them. Either way the prompt carries `outside` (the sources read) and the audit line records it; those approvals do not count towards suggested rules. If the marks cannot be read, a guarded call asks. See [when Fathom has read outside text](../guide/outside-content.md).

## Dry run

A dry run ([F-045](../features/F-045-agent-dry-run.md)) is a turn on a thread whose id starts with `dryrun-`. The middleware decides each call exactly as above (rules, tool settings, locked floors, the outside-content guard), then runs it only when it is an allowed built-in read of the vault, a `task` hand-off or `write_todos`. Every other call gets an error result that says what a real run would do ("would run", "would wait for the owner's approval", "would be blocked"); nothing interrupts and nothing is audited. A call that would bring outside content in marks the dry run's thread as a real run would, and the mark is deleted with the thread.

## Limits on exploring external systems

Each system page (`wiki/systems/<name>.md`) declares limits on how it may be explored, and the policy enforces them:

| Field | Meaning |
|---|---|
| `hosts` | allowed domains |
| `paths` | allowed (`+/x`) or blocked (`-/admin`) URL prefixes. An allowed prefix matches whole path segments: `+/api/v1/customers` allows `/api/v1/customers` and `/api/v1/customers/42`, not `/api/v1/customers-export`. A blocked prefix is a plain, case-insensitive prefix, so it blocks more |
| `methods` | allowed HTTP methods (API systems) |
| `safe_actions` | buttons or links that are safe to click (web systems) |
| `max_pages` / `max_requests` | per-task limits |
| `explore_mode` | `step` (ask before each navigation), `read-only` (navigate and read freely, ask for anything else), `free` (rules only) |

Anything outside these limits becomes `ask`, or `deny` if the page sets `over_limit: deny`.

**How the limits are applied: `CallContext` and the limit gate.** Before the policy decides a call, the middleware asks a `context_of` function for the call's `CallContext`: its source (`system:<name>`, or `mcp:chrome-devtools` for a page outside every system), the system's page fields (so a `when` can read `system.safe_actions`), the arguments the policy sees (a click gains `target`, below) and a **floor**. The floor comes from the system's limits (`SystemGate`): a host, path or method outside the page, `max_requests` or `max_pages` used up in this turn, `explore_mode`, or a system not bound to the agent. The decision is the stricter of the policy's decision and the floor, in the order `deny > ask > allow`. **The gate can only tighten a decision, never loosen it**: a `deny` rule stays `deny` whatever the limits say, and an `allow` rule becomes `ask` (or `deny`) when a limit is crossed. The approval prompt shows the reason as `limit: <what>`, for example `limit: over max_pages (2)`. The request budget is reserved when a call is decided, so parallel calls cannot overrun it.

**`http_request`** also refuses on its own, even after an approval, anything outside a registered API system: a URL in `path`, another host or a look-alike (`crm.example.com.evil.test`), `http://` when the system is `https://`, `..` or encoded `%2e%2e` segments, empty or encoded-slash segments, and unknown or non-API systems. A redirect is never followed: the agent gets the `3xx` status and the `Location` header.

## Web systems

Web systems are browsed through the Chrome DevTools MCP server, configured in `mcp.json` under the name `chrome-devtools`. A call's source depends on the page it acts on:

- **Navigation** (`navigate_page`, `new_page`, ...) is decided on the target URL: inside a system's `hosts` and `paths` it is `system:<name>`, outside every system it is `mcp:chrome-devtools` with an `ask` floor. A page of a registered web system that the agent does not bind is denied, as `http_request` to an unbound API system is.
- **Every other call** is decided on the current page. Fathom reads the selected page's URL from `list_pages` before each decision, because a page can move on its own (a redirect, a link, the owner). If the URL cannot be read, or two pages are marked selected, the page is unknown and the call asks.
- **A click's `target`** is the clicked element's label from the last `take_snapshot` (`uid=1_3 button "Delete record"` gives `target = "Delete record"`). The policy, the audit log and the approval prompt (`clicks: "Delete record"`) see it; the tool never does, and a `target` the model supplies is ignored. A uid that is not in the snapshot, a label that is malformed, repeated or forged (an element name holding a newline and a fake line), and any snapshot taken before the page changed give **no target**, so the `safe_actions` rule does not match and the click asks. Any action or navigation drops the labels; take a new snapshot first.
- `explore_mode: step` asks before every navigation; `read-only` lets the agent navigate and read, and asks for any action not in `safe_actions`; `free` leaves it to the rules. `max_pages` counts navigations (and actions that open a new page) per turn.
- `fathom approvals tools` lists the Chrome DevTools tools under `mcp:chrome-devtools`, with the decision for a page outside every system. Inside a system the `system:<name>` rules apply; use `fathom approvals explain <tool> --source system:<name>` to see them.

## Where it is enforced

The policy is enforced by a **tool-call middleware** (`ApprovalMiddleware`) applied to the orchestrator and to every subagent, including the `general-purpose` subagent that Deep Agents adds. `allow` runs the tool; `deny` returns an error result to the agent; `ask` pauses the graph with a LangGraph `interrupt` that the CLI (and later the web UI) answers. Deep Agents' own `interrupt_on` is not used. The policy file is re-read when it changes, and the decision is re-evaluated when a paused call resumes, so a rule tightened meanwhile still wins.

Separately from the policy, an agent whose `tools:` list lacks `files` has `write_file`, `edit_file` and `delete` blocked (see the [agent contract](agent-contract.md)); those calls are audited as denials.

Fathom's own MCP server ([F-012](../features/F-012-mcp-server.md)) goes through the same check, with `source: fathom-mcp` and `agent: mcp-client:<client name>`, and each call is audited. The shipped defaults allow its read tools and `approval_status`, and ask for its write tools. An `ask` on a write tool (`add_decision`, `add_source`, `update_action`) queues the call and returns `pending_approval` at once; the owner answers it in Waiting for you or with `fathom mcp approve|reject`, and the client reads the outcome with `approval_status` ([F-028](../features/F-028-mcp-write.md)). An `ask` on any other tool refuses the call and names the rule to add.

## Approving

- **Approval prompt** (the CLI, and Waiting for you in the web UI, with the same choices; MCP elicitation is not built). The CLI options are **a**pprove, **r**eject, **e**dit (replacement arguments as JSON, re-checked against the policy so an edit cannot route around a `deny`), **A**lways allow and **D**always deny. For an MCP tool, an "always" choice sets the tool's own setting (above). For any other tool it saves a rule straight away, with no extra confirmation: `{tool: <name>, source: <source>, decision: allow|deny}` for all agents, with the call's real source (`system:crm`, `custom`, ...). It replaces any existing rule with the same tool, source and agent and no `when` condition. `fathom approvals list` shows the saved rule. If an unconditional, more specific rule still decides that tool, the audit line records the note. Locked rules and `when` rules are left out of that check.
- **Comments.** After any choice the CLI asks `Comment (optional):`. A comment such as "approve, but never cc the vendor" is:
  - **passed to the agent** in the tool result: `Approved by owner. Owner comment (A-3f2a): never cc the vendor`, or `Rejected by owner (A-3f2a): <comment>` (a reject's comment is its message);
  - **recorded** as an owner answer (`kind: comment`) in `owner_answers`, so the agent may turn its lasting part into a working note with `add_note`, citing `A-3f2a` (the owner confirms the note first);
  - **audited**: the audit line carries `comment`, verbatim (it is the owner's text, not a tool argument, so it is not redacted).

  An "always" choice keeps its comment too; the saved rule is not changed by it. A comment never changes a decision, and neither does a note.
- **CLI:** `fathom approvals list`, `fathom approvals explain <tool> [--source] [--agent] [--args JSON]`, and `fathom approvals set <tool> <allow|ask|deny> --source <source> [--agent <name>]`. `set` prints the rule it saved, plus a note if another unconditional rule still takes precedence.
- **Web UI:** Settings → Approvals edits the default and the rules (`GET`/`PUT /api/settings/approvals`), lists the locked rules, and tries a call (`POST /api/settings/approvals/explain`). A save sends each rule with its number in the file (`id`; none for a new rule) and the file's version (a hash): rules are changed in place, removed or appended, and a file changed since it was read (an "always" answer, another tab, a hand edit) is refused with nothing written. Every rule is checked as the engine loads it, and the whole file must load before it is written.
- **Comments are kept.** Every writer of `approvals.yaml` (the web UI, `fathom approvals set`, `fathom systems add` and "always" answers) edits the file in place: rules that stay keep their place, quoting and the comment lines around them, removed rules go, and new rules are added at the end. Writers in one process take the same lock (`policy_file_lock`).
- **Audit:** every decision is written to `audit.jsonl` in the Fathom home (mode 0600), recording the agent, the call's `source` (`builtin`, `custom`, `mcp:<server>` or `system:<name>`), the tool, its arguments (secret-looking keys redacted; a click shows its `target`), the decision, the rule that matched, who approved it and any owner comment.
- **Every tool:** `fathom approvals tools [--agent <name>]` lists every tool each agent can bind, grouped by source, with its decision and the rule behind it (decided without arguments: a `when` rule is noted as "conditions may change it"; an MCP tool shows its setting). `fathom mcp-servers test` starts each MCP server, records its tools and shows what each call gets; `fathom mcp-servers tools` lists the recorded tools with their settings.
