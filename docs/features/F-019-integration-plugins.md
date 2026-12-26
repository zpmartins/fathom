# F-019: Integrations: connections and plugins

| | |
|---|---|
| **Status** | Shipped (offline; not yet run against real servers) |
| **Phase** | 2 |
| **Depends on** | F-002, F-007, F-013, F-014 |
| **Decisions** | [ADR-0018](../decisions/0018-platform-independent-connections.md): Fathom names no outside service; [ADR-0014](../decisions/0014-integrations-as-plugins.md): integrations are data over MCP, never core code. |

## Summary
Fathom works with whatever tools you use, as long as they have an MCP server. You add the server once; **connections** say which server and tools do each job Fathom does by itself, and **plugins** bring ready-made agents for a kind of tool. No mail, chat, issue or wiki service is named or preferred.

## Why
Fathom is only as useful as what it can see, and everyone's tools differ. Tying features to named services made them useless to anyone else and put those services' tool names in Fathom's upkeep. So every integration relies on MCP and everything is platform independent.

## User stories
- As the owner, I add my mail, calendar, issue tracker and wiki as MCP servers, whoever makes them, and every Fathom feature can use them.
- As the owner, I change to another tool by picking another server, and lose no feature.
- As the owner, I know that an agent's reading runs as I set it, sending and changing ask me, and deleting is refused.

## Behaviour

```mermaid
flowchart LR
  subgraph S["Your MCP servers (mcp.json)"]
    m["mail"]
    c["calendar"]
    t["issue tracker"]
    w["team wiki"]
    h["team chat"]
  end
  subgraph C["Connections: jobs Fathom does itself, no model"]
    c1["Capture from email"]
    c2["Calendar"]
    c3["Issue tracker"]
    c4["Status pages"]
    c5["Received files"]
    c6["Drafted replies"]
  end
  subgraph P["Agents (plugins)"]
    p1["inbox-calendar (built in)"]
    p2["work-tracker"]
    p3["chat"]
  end
  m --> c1 & c5 & c6 & p1
  c --> c2 & p1
  t --> c3 & p2
  w --> c4 & p2
  h --> c6 & p3
```

### Connections
For each job you pick a server, its tool, the tool's arguments (JSON with `{placeholders}` Fathom fills in) and where each answer is in the reply (a dotted path such as `issue.status.name`). The [connections guide](../guide/connections.md) shows it in pictures.

| Job | Used by | `config.yaml` |
|---|---|---|
| Capture from email | tagged mails become captures ([F-037](F-037-mail-capture.md)), with their files ([F-041](F-041-mail-attachments.md)) | `mail_capture.source` |
| Calendar | `[fathom event]` mails ([F-038](F-038-calendar-capture.md)) | `mail_capture.calendar` |
| Issue tracker | to-dos that follow an issue ([F-048](F-048-issue-todos.md)) | `issue_todos.source` |
| Status pages | publishing a status report ([F-049](F-049-status-publish.md)) | `publish.source` |
| Received files | `attach_file` and captured mails fetch a file's bytes ([F-020](F-020-received-files.md)) | `downloads` |
| Drafted replies | which servers send the mail and chat replies you reviewed ([F-007](F-007-email-calendar.md)) | `drafts` |

A connection to a server missing from `mcp.json` is refused. A tool set to Block in Settings → MCP servers is not called, except the download tool: block that one to keep agents from calling it, and Fathom's own code still fetches files with it, so the bytes never pass through a model.

### Plugins
A plugin is a folder of data, `src/fathom/resources/plugins/<name>/`: an agent, its approval rules, and settings that name your MCP servers.

| Plugin | Asks for | Agent |
|---|---|---|
| `work-tracker` (Issues and team wiki) | the server of your issue tracker, and of your team wiki if you have one (they may be the same) | `work-tracker` |
| `chat` (Chat) | the server that reads your chats | `chat` |
| `code` (Source code) | nothing: repositories are local clones read with git ([F-026](F-026-code-sources.md)) | `code-analyst` |

- **Rules** follow one pattern for the servers you named: list, get and search are suggested to run; send, create, update and move ask; delete is denied. Each MCP tool still runs only by its own setting ([ADR-0016](../decisions/0016-mcp-tool-settings-and-human-only-settings.md)).
- **Enable** checks first, then writes: the rules go into `approvals.yaml` (comments kept), the agents into your agents folder (each with a `.fathom-plugin` marker), and `plugins: {<name>: {<settings>}}` into `config.yaml`. It refuses when an agent of the same name exists that the plugin did not create (unless "replace"). Enabling again with other servers swaps the old rules for new ones. A rule or agent tool that uses a setting left empty is left out.
- **Disable** takes the rules, agents and config entry out again. Your MCP servers and secrets stay.
- A plugin may also bring MCP servers and secrets of its own; none of the shipped ones does.

## Interfaces
| Interface | What the user does |
|---|---|
| Web UI | Settings → Integrations: **Capture from email**, **Issue to-dos**, **Connections** (one row per job: Connect, Change, Disconnect) and **Agents for your tools** (the plugins) |
| CLI | `fathom connections`; `fathom plugins list`, `show <name>`, `enable <name> [--set key=value] [--replace]`, `disable <name>` |
| API | `GET/PUT /api/settings/connections`; `GET /api/settings/plugins`, `POST` and `DELETE /api/settings/plugins/{name}` |

## What it touches
- **Code:** `core/connections.py`, `core/plugins.py`, `core/upgrade.py`, `core/config.py`, `web/src/screens/settings/Connections.tsx`, `Plugins.tsx`.
- **Fathom home:** `config.yaml`, `approvals.yaml`, the agents folder; `mcp.json` and `.env` only for a plugin with servers or secrets of its own.
- **Vault:** nothing directly.

## Upgrading from 0.1.0
0.1.0 shipped integrations for named services. The first `fathom` command after the update converts a home that used them, once, and says what it did:

| Before (0.1.0) | After |
|---|---|
| The old integrations' MCP servers, rules and secrets | Stay exactly as they are; they are now simply yours |
| Their agents | Stay, with your model choice; they are now your own agents, so edit or delete them freely |
| What the integrations did (read mail, move issues, publish, ...) | Written out as connections, visible in Settings → Integrations |
| The issue and publishing sections of `config.yaml`, and the publishing keys on wiki pages | Renamed: `issue_todos:`, `publish:`, `publish_space:`, `publish_page:` (one vault commit) |

The old file is kept as `config.yaml.0.1.0`. Something the old integration still missed (such as a site id for issues and publishing) is still to be filled in, and the upgrade says so. The capture word for an issue is now `issue` or `ticket`; to-dos that are already linked keep working.

## Acceptance criteria
Tests: `tests/test_connections.py`, `tests/test_plugins.py`, `tests/test_upgrade.py`, `connections.test.tsx`.

- [x] No source file names an outside work service, except the upgrade's own data.
- [x] Every job can be connected to any server, changed and disconnected, in Settings and in `config.yaml`; a missing server is refused.
- [x] Enabling a plugin writes rules and agents for the servers named; changing a server swaps them; disabling takes them out.
- [x] A hand-made agent of the same name is never replaced or removed unless the owner asks.
- [x] A 0.1.0 home keeps its servers, rules, agents and secrets, and its features keep working.
- [ ] Checked live against the owner's servers.

## Known limits
- Each job's tool must reply in JSON.
- You write the arguments and reply paths yourself. Fathom does not guess them.
- Sign-in happens in the MCP server, not in Fathom.
