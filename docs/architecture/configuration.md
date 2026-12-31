# Configuration

All behaviour that differs between users or environments lives in configuration, not in code. Configuration files sit in the Fathom home folder (default `~/.fathom/`, overridable with `FATHOM_HOME`). `FATHOM_DUMMY=1` (or `--dummy`) runs with no model and no MCP server ([F-034](../features/F-034-dummy-mode.md)). The vault path is one of the settings.

| File | Holds | In git? |
|---|---|---|
| `config.yaml` | vault path, model profiles, orchestrator settings, systems, routines, MCP-server exposure, UI settings | yes (Fathom home repo, optional) |
| `mcp.json` | MCP servers Fathom connects to, in the standard `{"mcpServers": {…}}` shape; secrets only as `${NAME}` references | yes, with no secrets inline |
| `routines/` | your own routine files (`<name>.md`), which add to or replace the built-in ones | yes |
| `approvals.yaml` | the approval policy (see [approval policy](approval-policy.md)) | yes |
| `mcp_tools.json` | every tool each MCP server has offered (name, description, fingerprint, first and last seen) and the owner's setting for each: `allow`, `ask` or `deny` (mode 0600; written by Fathom when a server starts, and by Settings → MCP servers, `fathom mcp-servers set` and "always" answers) | yes |
| `names/` | your own naming styles (`<id>.yaml`), see [below](#naming-styles) | yes |
| `.env` | secrets: API keys, tokens | **never** |
| `.env.retired` | secret values removed or replaced in `.env`, kept so they stay masked (mode 0600; JSON list) | **never** |
| `evals.yaml` | your evaluation questions for `fathom eval` ([F-024](../features/F-024-wiki-health.md)); `fathom demo` writes questions about the demo | yes |
| `evals/` | evaluation results, one JSON file per run (with the answers) | no |
| `first-run.json` | the outcome and note of each `fathom first-run` step ([F-033](../features/F-033-setup-check.md)) | no |

Everything can be edited in **Web UI → Settings** or by hand. Changes are validated against a schema before they are saved.

**Only the owner changes these files.** Agents cannot read or write the Fathom home, the agents folders or the system pages in `wiki/systems/`, nor call Fathom's own web server: locked rules deny such calls whatever `approvals.yaml` says (see [agents never change settings](approval-policy.md#agents-never-change-settings)).

## `config.yaml` (shape)

```yaml
vault: ~/Knowledge                      # the vault folder (its own git repo)
me: [Ana Silva, Ana]                    # the names you go by on to-dos; the rest is "waiting on others"

models:                                 # model profiles
  main:  {provider: openai-compatible, base_url: https://llm.example.com/v1, model: general-large, api_key_env: MODEL_API_KEY}
  fast:  {provider: anthropic, model: claude-haiku-5-5}   # its key: ANTHROPIC_API_KEY
  embedding: {provider: openai-compatible, base_url: http://localhost:11434/v1, model: nomic-embed-text, kind: embedding}

orchestrator:
  model: main
  agents_dirs: [agents]                   # the user's own agents (<Fathom home>/agents); built-ins are implicit

search:
  embedding_profile: embedding

mcp_timeout_s: 60                       # seconds to start an MCP server, and for each MCP call

routines:                               # see "Routines" below
  inbox:         {schedule: "*/30 7-19 * * 1-5"}
  daily-brief:   {schedule: "0 7 * * 1-5"}
  weekly-review: {schedule: "0 16 * * 5", enabled: false}

mcp_server:                             # Fathom as an MCP server (F-012)
  expose: [read, capture]               # read; capture (to-dos and notes into wiki/inbox.md, worklog lines); write (decisions, sources, tasks; each waits for your approval, F-028); agents (ask the assistant or an agent you offer, run a routine; inside fathom serve only, F-012)
  http: {enabled: true}                 # serve /mcp inside fathom serve

web:
  host: 127.0.0.1                       # loopback only: 127.0.0.1, localhost or ::1 (ADR-0017)
  port: 8765

mail_capture:                           # see "Capture from email" below; off by default
  enabled: true
  tag: "[fathom]"
  safe_senders: [you@work.example]      # the only senders a capture is taken from
  schedule: "*/10 * * * *"
  review: false                         # true: captures wait in Waiting for you first
  attachments: false                    # true: keep a captured mail's files (F-041)

notify:                                 # see "Notifications" below; off when absent
  url_env: FATHOM_NOTIFY_URL            # or url: https://ntfy.sh/<your-topic>
  when: [waiting, error]

backup:                                 # see "Vault backup" below; off without a remote
  remote: git@github.com:me/knowledge-backup.git
  schedule: "0 3 * * *"

digest:                                 # see "Weekly digest" below; off by default
  enabled: true
  schedule: "0 8 * * 1"

themes:                                 # see "Themes" below; on by default
  enabled: true
  schedule: "15 2 * * *"

gardener:                               # see "Gardener" below; on by default
  enabled: true
  schedule: "30 2 * * *"
  archive_after_days: 365               # F-032: propose archiving old, unused records (0: never)

clip:                                   # see "Web clipper and images" below
  allow_private: false                  # true: clip intranet pages too

images:
  describe: true                        # an ingested image gets a description beside it
  model: null                           # a chat profile that reads images; null: the orchestrator's

tracing:                                # see "Monitoring" below; off by default
  enabled: true
  project: fathom

prep:                                   # see "Meeting prep notices" below; on by default
  minutes_before: 10
  details: false

code:                                   # see "Repositories as sources" below; none by default
  repos:
    billing: {path: ~/src/billing, platform: billing, url: "https://github.com/acme/billing"}
  schedule: "30 2 * * *"                # optional: fathom serve syncs every night
```

**`me`.** The names, aliases or emails you go by on to-do lines (`👤 [[Ana]]`), or your person page's name. Open to-dos owned by anyone else are what you wait on ([F-004](../features/F-004-action-items.md)). Empty by default; the web UI's To-dos → Waiting on others asks for it and saves it here.

**Agent folders.** The built-in agents are always searched first, so they are implicit in `agents_dirs` and need no entry. Relative entries (such as the default `agents`) resolve against the Fathom home, not the current directory, so the default is `<Fathom home>/agents/`, the folder `fathom agents new`, `fathom agents import` and Settings → Agents write to. A later folder overrides an earlier one with the same agent name.

## `search`

```yaml
search:
  embedding_profile: embedding   # a model profile with kind: embedding; null = keyword search only
  chunk_chars: 2000              # largest chunk of a page, 200 to 20000
  graph_weight: 0.3              # how much the links between results count (0 to 1; 0: words only), F-031
  recency_weight: 0.1            # bonus for newer pages (0 to 2; 0: none)
  recency_half_life_days: 90     # the bonus halves every this many days
```

- `embedding_profile` names an embedding profile under `models:`. The default is `embedding`. `fathom setup --search` or Settings → Keys & models → **Search model** sets it up ([the search model](../guide/choose-a-model.md#the-search-model)). With `null`, or when the profile is missing or the endpoint cannot be reached, search uses keywords only and says so in one line. Neither a search nor a session fails because of the index.
- Changing the profile (or its model or `base_url`) changes the index's `model_id`, which triggers a full rebuild at the next sync. `fathom reindex --full` forces one.
- Every search is ranked again by the links between its results and by page dates ([F-031](../features/F-031-graph-time-search.md)); `graph_weight` and `recency_weight` set how much, and 0 turns either off. No index rebuild is needed.
- Changing `chunk_chars` takes effect for pages that change; run `fathom reindex --full` to re-split everything.

## `mcp.json`

The MCP servers Fathom connects to, in the shape other MCP clients use:

```json
{
  "mcpServers": {
    "mail":     {"command": "npx", "args": ["-y", "some-mail-mcp"], "env": {"MAIL_TOKEN": "${MAIL_TOKEN}"}},
    "calendar": {"url": "https://calendar.example.com/mcp", "headers": {"Authorization": "Bearer ${CAL_TOKEN}"}},
    "chrome-devtools": {"command": "npx", "args": ["-y", "chrome-devtools-mcp@latest"]}
  }
}
```

- Each server has a lowercase name (`^[a-z][a-z0-9-]{0,63}$`) and either `command` (with `args`, `env`, `cwd`; transport `stdio`) or `url` (with `headers`; transport `streamable_http`, or `sse` if set). `disabled: true` turns one off. Unknown fields are errors, reported by `fathom config check` with the file and the line.
- **Secrets are references.** A value in `env`, `args` or `headers` may contain `${NAME}`. It is resolved from `.env` first, then the process environment, only when the server is started. The resolved value is never written back, logged or printed. A missing secret makes that server fail to start with "secret NAME is not set (fathom secret set NAME)".
- A server starts only when an agent lists it (`mcp:<server>` in its `tools:`, or a system that needs it). Servers start in parallel, so a session waits at most `mcp_timeout_s` for them. A server that is missing, crashes or does not answer is named in one line, and the other servers and agents keep working. A call that hangs ends after `mcp_timeout_s` with an error result to the agent.
- Every MCP tool result is scanned for secret values (every `.env` value, every `${NAME}` referenced in `mcp.json`, every system's `auth` variable and model key, and every value in `.env.retired`, 6 characters or more) and they are replaced with `***` before the agent sees them.
- The web-system server must be named `chrome-devtools`.
- `fathom mcp-servers test [name]` starts each server, records the tools it offers in `mcp_tools.json` and lists them with what a call gets now, without printing a secret. It exits 1 if a server failed.
- **Each tool has its own setting.** A tool runs only by the owner's setting for it (`allow`, `ask`, `deny`); a tool with no setting, or one whose description or inputs changed since it was set, asks (a blocked tool stays blocked). Set them in Settings → MCP servers or with `fathom mcp-servers set <server> <allow|ask|deny|unset> <tool>...`; `fathom mcp-servers tools [server]` lists them. Removing a server in Settings forgets its tools. See [one setting per MCP tool](approval-policy.md#mcp-tools-one-setting-per-tool).

`mcp_tools.json` (written by Fathom; edit it through Settings or the CLI):

```json
{
  "servers": {
    "mail": {
      "listed_at": "2026-12-17T09:12:03+00:00",
      "tools": {
        "search_messages": {"description": "Search the mailbox", "fingerprint": "3f9c1a7d0b2e4c55",
                            "first_seen": "2026-12-17T09:12:03+00:00", "last_seen": "2026-12-17T09:12:03+00:00",
                            "permission": "allow", "approved_fingerprint": "3f9c1a7d0b2e4c55",
                            "set_at": "2026-12-17T09:14:40+00:00", "set_by": "web"},
        "send_message":    {"description": "Send an email", "fingerprint": "a01d5e9b77c3f210",
                            "first_seen": "2026-12-17T09:12:03+00:00", "last_seen": "2026-12-17T09:12:03+00:00"}
      }
    }
  }
}
```

Here `search_messages` runs without asking, and `send_message`, with no `permission`, asks.
- **Under Docker** the image bundles no MCP servers ([ADR-0012](../decisions/0012-docker-deployment.md)): use a `url` server, or extend the image with the server's runtime.

## Routines

A routine is a prompt file. The built-in ones are `inbox`, `daily-brief` and `weekly-review`; a file `<Fathom home>/routines/<name>.md` adds a routine, or replaces the built-in one with the same name. The name must match `^[a-z][a-z0-9-]{0,63}$` (other files are skipped). The file may start with frontmatter holding a `description:`.

`routines:` in `config.yaml` says when each routine runs. Each entry (`RoutineCfg`) has:

| Field | Meaning | Default |
|---|---|---|
| `schedule` | when to run, in standard crontab syntax (`minute hour day month weekday`; weekday 0 and 7 are Sunday, so `1-5` is Monday to Friday; when both day and weekday are set, either one matching runs it); checked by `fathom config check` | none: run only by hand |
| `enabled` | `false` keeps the routine from being scheduled | `true` |

A routine runs on schedule only while `fathom serve` runs. `fathom run <name>` runs one now. Cron times are in the local time of the machine that runs `fathom serve`; in Docker that is UTC unless you set `TZ` (see [getting started](../guide/getting-started.md#run-it-in-docker)). `fathom routines list` shows each routine with its schedule, whether it is enabled and its description, and warns about a `routines:` entry with no file.

## Connections

Which of your MCP servers does which job ([F-019](../features/F-019-integration-plugins.md), [ADR-0018](../decisions/0018-platform-independent-connections.md)). Settings → Integrations edits them, `fathom connections` lists them, and the [guide](../guide/connections.md) has examples. Every `server` is a name in `mcp.json`; `args` are templates whose `{words}` Fathom fills in (a lone placeholder keeps its type); the other fields are dotted paths into the tool's JSON reply (`.` for a reply that is itself the list).

| Key | Job |
|---|---|
| `mail_capture.source`, `mail_capture.calendar` | read mail, add an event: see [Capture from email](#capture-from-email) |
| `issue_todos.source` | read and move an issue: see [Issue to-dos](#issue-to-dos) |
| `publish.source` | create and update a page: see [Publishing status pages](#publishing-status-pages) |
| `downloads` | a list, one entry for each server that hands over a file's bytes ([F-020](../features/F-020-received-files.md)): `server`, `tool`, `arg` (the argument that names the file), `content` (the reply's base64 field) and `about` (what to pass, told to the agents) |
| `drafts` | the servers that send reviewed replies: `mail_server` (default `mail`) and `chat_server` (default `chat`) |

## Issue to-dos

`issue_todos:` (`IssueTodosCfg`, [F-048](../features/F-048-issue-todos.md)) links to-dos that name an issue (`🎫 ABC-123`) to your issue tracker, both ways:

| Key | Default | What |
|---|---|---|
| `enabled` | `false` | `fathom serve` checks the linked issues on `schedule` |
| `schedule` | `"*/30 * * * *"` | crontab |
| `source` | unset | `server`; `get` (`tool`, `args`, `status` path, optional `category` path for trackers that group statuses); optional `transitions` (`tool`, `args`, `items`, `id`, `name`, `category` paths) for trackers that list named moves; `transition` (`tool`, `args`); `done`, the statuses or groups that mean done (default done, closed, resolved, completed). Placeholders: `{key}`, `{number}`, and `{transition}` (the chosen move's id) |

State in `<home>/issue-todos.json` (0600). In dummy mode a dummy tracker answers (`dummy-issues.json`).

## Publishing status pages

`publish:` (`PublishCfg`, [F-049](../features/F-049-status-publish.md)) has one key, `source`: `server`, `space` (the default place for new pages: a space, folder or parent page id), `create` (`tool`, `args` with `{title}`, `{body}` (Markdown) and `{space}`, and `id`, the path of the new page's id in the reply) and `update` (`tool`, `args` with `{page}`, `{title}`, `{body}`). A page's own `publish_space:` overrides the default place.

## Workflows

Agent workflows ([F-043](../features/F-043-agent-workflows.md)) are files in `<home>/workflows/<name>.yaml` (the name: small letters, digits and dashes). Keys: `description`, `input` (what the Run box asks for) and `steps`, a list of up to 20 steps, each with an `id` and one of: `prompt` (an agent step; `agent:` names an enabled agent, else Fathom answers), `approval` (a stop that waits for the owner, with its question) or `branch` (a list of `{contains, go}` rules, with `otherwise`). `next` (or a branch's `go`/`otherwise`) names a later step or `end`; the default is the step below. Prompts can use `{{input}}` and `{{<earlier agent step>}}`. Runs and their checkpoints are in `<home>/workflows.sqlite` (0600). Settings → Workflows writes the same files; `fathom workflow check FILE` checks one. Every version of a workflow is kept in the same database.

`workflow_schedules:` in `config.yaml` runs workflows on a timer while `fathom serve` runs. Settings → Workflows and `fathom workflow schedule` write it; each entry has a short name of its own (`WorkflowScheduleCfg`):

```yaml
workflow_schedules:
  status-update-3f2a:
    workflow: status-update
    schedule: "0 16 * * 5"        # crontab, like a routine's
    input: the Kelp weekly sync   # optional: what each run starts with
    enabled: false                # optional: keep it, but don't run it
```

## Naming styles

What the web UI calls things ([F-050](../features/F-050-own-naming-styles.md)). Your own styles are files in `<home>/names/<id>.yaml` (the name: small letters, digits and dashes; not the id of a built-in style: `plain`, `formal`, `nautical`, `galaxy`, `epic-quest`, `pirates`), written by Settings → Appearance or by hand:

```yaml
title: Space            # needed; shown on its card
hint: Missions and stations
base: plain             # a built-in style's id (default: plain): every word left out
picture: none           # none, fleet-map, star-map, quest-map or treasure-map; left out: the base style's
initiative: Mission
initiatives: Missions
platform: Station
platforms: Stations
status:
  red: Mayday
```

Every word you can set is in [`formal.yaml`](../../src/fathom/resources/names/formal.yaml), with the word the vault uses. Words are text on one line, up to 40 characters (`hint` and `communities_hint` up to 160); put a number in quotes. A file with a mistake is not used, and Settings → Appearance says why. Which style is shown is kept in each browser.

## Remote agents

Remote agents over A2A ([F-042](../features/F-042-remote-agents-a2a.md)) are listed in `<home>/remote_agents.json` (0600), written by Settings → Agents → Remote agents and `fathom remote-agents`. Each entry, by name: `url` (the Agent Card or the agent's base `https://` address; `http://` only for loopback), `description`, `token` (the *name* of a secret in `.env` with its bearer token, or null), `permission` (`run`, `ask`, `block`, or null: it asks), and what **Check** read from its card (`card_name`, `card_description`, `skills`, `endpoint`, `version`, `checked`). At most 20 agents.

## Notifications

A scheduled routine that stops for you (an approval, a question or a note to confirm) or fails can send a notice, so it does not sit unseen while you are away. `notify:` in `config.yaml` (`NotifyCfg`) has:

| Field | Meaning | Default |
|---|---|---|
| `url` | where to POST the notice (`http://` or `https://`) | none |
| `url_env` | the name of a secret holding the URL instead (use it when the URL itself is the secret, as a private ntfy topic or a Slack webhook is); set `url` or `url_env`, not both | none |
| `auth_env` | the name of a secret sent as `Authorization: Bearer <value>` | none |
| `when` | which outcomes send a notice: `waiting`, `error`, `done` | `[waiting, error]` |
| `format` | `text`: a plain-text body with `Title` and `Tags` headers, for [ntfy](https://ntfy.sh) and anything that takes a plain-text POST. `json`: `{"title", "message", "text"}`, for a Slack incoming webhook or a Gotify server (`/message`, with its app token in `auth_env`) | `text` |

With neither `url` nor `url_env`, nothing is sent. The notice is one line such as `Fathom: daily-brief is waiting for you (an approval or a question).` It names the routine and the outcome only, never vault content, and known secret values are masked out of it. Only a 2xx answer counts as delivered; redirects are not followed, and `fathom notify test` names where the URL redirects to. A notice that cannot be sent (an HTTP error, 15 seconds at most) is logged and dropped; it never stops a routine. `fathom notify test` sends a test notice and says why it failed if it did.

A `waiting` or `error` notice is sent once per routine thread: the last one delivered is kept in `<Fathom home>/notify-state.json`. A run skipped because the routine still waits, or failing again on the same day's thread, sends nothing more; a notice that could not be delivered is tried again on the routine's next scheduled run, as is a wait that began in `fathom run` or before `notify:` was set. A `done` run makes the next wait or failure news again.

A saved weekly digest (`digest:`, below) sends its own one-line notice with counts only, whatever `when` says, unless `digest.notify` is `false`.

Only scheduled runs (`fathom serve`) send notices. The web UI can also show a browser notification for anything new that waits, chat threads included, while its tab is in the background: turn it on in Settings → Appearance.

## Vault backup

The vault is a git repository, so it can be pushed to a private repository elsewhere (GitHub, GitLab, a server, another disk). `backup:` in `config.yaml` (`BackupCfg`) has:

| Field | Meaning | Default |
|---|---|---|
| `remote` | where to push: an `https://`, `ssh://` or `file://` URL, `[user@]host:path` (a host alias from `~/.ssh/config` works), or an absolute folder (`/...`, `~/...`). An `https://` URL takes no user part (a token can hide there): such a remote is refused; use `auth_env` and `username` | none (no backups) |
| `branch` | the branch on the remote | `main` |
| `auth_env` | for HTTPS: the name of a secret holding an access token (for GitHub, a fine-grained token with contents read and write on that one repository) | none |
| `username` | the user name sent with the token | `x-access-token` |
| `schedule` | when `fathom serve` backs up (crontab, local time) | `0 3 * * *` |
| `enabled` | `false` keeps the settings but stops scheduled backups | `true` |

A backup first commits your own uncommitted edits (as `owner edits`; an open meeting capture stays out, as in every commit), then pushes that commit to `refs/heads/<branch>` on the remote. **It never force-pushes:** if the remote branch has commits the vault lacks, the push is refused and reported, and the remote is left as it was (your edits are still committed in the vault, and pushed by the next backup that succeeds). The remote is given to git on the command line, so nothing is added to the vault's own git config. Over HTTPS the token reaches git only through `GIT_ASKPASS` (a script in the Fathom home, mode 0700, removed after the push, that reads the token from git's environment), never on a command line or on disk, and any stored git credential helper is turned off. git never prompts: a missing credential fails the backup. Over SSH, git uses your SSH key, agent and `~/.ssh/config` as usual, with `BatchMode` so it never asks for a passphrase; a `GIT_SSH_COMMAND`, `GIT_SSH` or `core.sshCommand` you set is used as it is. A backup runs on its own scheduler thread, so a slow push never delays a routine.

`fathom backup run` backs up now; `fathom backup status` shows the settings and the latest attempts. Each attempt is one JSON line in `<Fathom home>/backup.log` (time, result, commit, a short detail with secret values and URL user parts masked). In the web UI, Settings → Schedules has a Backup card: remote, branch, token secret and schedule, on/off, **Back up now**, and the latest attempts; saving applies without restarting `fathom serve`. A scheduled backup that fails sends a notice when `notify:` is set (at most once a day).

## Weekly digest

A "what changed" page for the past week ([F-018](../features/F-018-weekly-digest.md)): tasks done, new, overdue and due in the next 7 days, initiative and platform status changes, meetings, new and most-updated pages. It is read from the vault's git history, like the progress dashboards; **no model is called**. `digest:` in `config.yaml` (`DigestCfg`) has:

| Field | Meaning | Default |
|---|---|---|
| `enabled` | `true`: `fathom serve` saves a digest on the schedule | `false` |
| `schedule` | when (crontab, local time) | `0 8 * * 1` (Mondays at 08:00) |
| `days` | the length of the period, in whole days ending the day before it runs (1 to 31), so one digest starts where the last ended | `7` |
| `notify` | also send a one-line notice when `notify:` is set (counts only, never page content) | `true` |

A saved digest is `wiki/digests/<last day>.md` (`type: analysis`, tag `digest`), committed on its own as `digest: <first day> to <last day>`, after your own edits are committed. A later digest leaves digest commits and pages out. If it fails, a notice says so (when `error` is in `notify.when`). `fathom digest [--days N] [--end YYYY-MM-DD] [--save]` prints one, up to today (and saves it with `--save`); in the web UI, Activity opens with **What changed**, a week at a time, with **Save as a page**.

## Themes

Every night `fathom serve` refreshes the theme pages in `wiki/themes/` from the graph of the wiki, with no model, in one commit when something changed ([F-030](../features/F-030-themes.md)). `fathom themes --write` does it now. `themes:` in `config.yaml` (`ThemesCfg`) has `enabled` (default `true`) and `schedule` (default `15 2 * * *`, every night at 02:15).

## Gardener

Every night `fathom serve` runs the gardener ([F-029](../features/F-029-gardener.md)): it reads the wiki with **no model** and proposes one change set (index lines, older facts struck through, additions to `AGENTS.md`), kept in `<home>/gardener.json` until you accept or reject it in Waiting for you or with `fathom garden accept|reject`. `gardener:` in `config.yaml` (`GardenerCfg`) has:

| Field | Meaning | Default |
|---|---|---|
| `enabled` | `true`: `fathom serve` proposes a set on the schedule | `true` |
| `schedule` | when (crontab, local time) | `30 2 * * *` (every night at 02:30) |
| `notify` | send a one-line notice (counts only) when a set waits and `notify:` has a URL | `true` |
| `archive_after_days` | propose `archived:` for a meeting, source, analysis, digest or loose page whose last date is older than this, with no open to-do and no link from a page in use ([F-032](../features/F-032-intake-forgetting.md)); 0 never proposes archiving | `365` |

## Web clipper and images

`fathom clip URL` and Capture → Web page save a page's text in `raw/web/` ([F-032](../features/F-032-intake-forgetting.md)). `clip:` (`ClipCfg`) has `allow_private` (default `false`): with `false`, an address that is or resolves to a private, loopback or link-local network is refused, so a link cannot make Fathom read your own network; set `true` to clip intranet pages.

`fathom ingest` of an image asks a chat model to describe it once. `images:` (`ImagesCfg`) has `describe` (default `true`; `false` stores images only) and `model` (a model profile that accepts images; default: `orchestrator.model`). The call counts toward the monthly budget like any other.

## Wiki health and evaluation

`fathom health` and Notes → **Wiki health** measure the wiki with no model and need no settings ([F-024](../features/F-024-wiki-health.md)). The evaluation questions live in `<home>/evals.yaml`, a YAML list:

```yaml
- id: tidepool-lead
  category: extraction        # extraction | multi-session | temporal | knowledge-update | abstention
  question: Who is the tech lead of Tidepool?
  expect: [Lena Fischer]      # terms the answer must contain
  cite: [tidepool]            # pages the answer must cite as [[page]]
- id: harbor-budget-2028
  category: abstention
  question: What is Harbor's approved budget for 2028?
  abstain: true               # the answer must say the wiki has nothing (the default for abstention)
```

`fathom eval --check` checks the file without asking anything. `fathom eval` asks every question (each in a fresh thread, so it calls your model and costs tokens) and saves the run to `<home>/evals/<timestamp>.json`.

## Model profiles

A new home has one chat profile, `main`, with no model chosen (`model: ""`). `fathom setup`, or Settings → Keys & models → **Set up a model**, fills it in: provider, `base_url`, model and key ([choose your model](../guide/choose-a-model.md)). It stores a new key as `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` for those two, and otherwise as `MODEL_API_KEY` (the default profile) or `<PROFILE>_MODEL_API_KEY`, never over a key that another server's profile reads. Until a model is chosen, sessions open and every screen works; only a turn fails, saying what to run. Homes made by an older version start with Anthropic example profiles; while their key is not set they count as "no model chosen", and the wizard replaces them.

The search model is a profile of its own, `embedding` (`kind: embedding`), written by `fathom setup --search` or Settings → Keys & models → **Search model**. Its key goes under `EMBEDDING_MODEL_API_KEY`, or `OPENAI_API_KEY` when that is free or holds the same key. With no key typed, it uses the one another profile of the same server has. Setting up either model never changes the other's profile, and never replaces a key only the other uses; a key both share changes for both when you give the chat model a new one.


- `provider` is any LangChain chat or embedding provider (`anthropic`, `openai`, `azure_openai`, `google_genai`, `ollama`, …) or `openai-compatible`. The `openai-compatible` provider covers vLLM, LiteLLM, LM Studio, corporate gateways and Ollama's `/v1` API. `base_url` also applies to `openai` and `anthropic` (a proxy in front of them).
- Keys are referenced by environment variable name (`api_key_env`), never written inline. The value is read from `.env` in the Fathom home first, then from the process environment. A profile without `api_key_env` uses the provider's usual variable: `ANTHROPIC_API_KEY` for `anthropic`, `OPENAI_API_KEY` for `openai` (other providers: none, so the provider library's own lookup applies). Set a key with `fathom secret set <NAME>`.
- If the provider rejects the key or cannot be reached, `fathom` prints one error line and exits with status 1. The key is never printed.
- Each agent picks a profile by name. Which provider may see which data is the user's call, made here. See "Choosing a model for each agent" below.
- Changing the embedding profile triggers a full re-index.
- `cap` (optional, chat profiles) is what the model may use in a month before Fathom asks you: `{monthly_usd, monthly_tokens}`. See "Token limits and model caps" below.
- `price` (optional, chat profiles) is what the model costs in US dollars per million tokens: `{input, output, cache_read, cache_write}`, the last two defaulting to the input price. Copy it from your provider's price page; Fathom ships no prices. See "Usage and the monthly budget" below.

### Choosing a model for each agent

`orchestrator.model` is the **default**: the orchestrator runs on it, and so does every agent whose `agent.yaml` has no `model:`. An agent with `model: <profile>` runs on that profile instead. The profile must be a chat profile; an embedding profile is refused.

```yaml
# ~/.fathom/agents/librarian/agent.yaml
model: fast        # this agent only; remove the line to follow the default again
```

Three ways to set it, all writing the same files:

- **Web UI.** Settings → Agents → open an agent → **Model** (the first entry, "default (main)", follows the default). A built-in agent is copied to your agents folder first, as for any other change. Settings → Keys & models → **Models** sets the **Default model** and adds, edits and removes profiles (name, provider, model, kind, server address, key variable); each profile shows what uses it.
- **CLI.** `fathom agents model <agent> [<profile>|default]` shows or sets one agent's model; `fathom config models` lists the profiles and what uses each; `fathom config default-model [<profile>]` shows or sets the default.
- **Files.** `model:` in the agent's `agent.yaml`, and `orchestrator.model` and `models:` in `config.yaml`.

Rules that keep it working: a profile still in use (the default, search's `embedding_profile`, or any agent) cannot be removed, and cannot switch between chat and embedding, until whatever uses it picks another. Editing a profile keeps its `price` and the comments in `config.yaml`. The web form offers the providers Fathom installs (`openai-compatible`, `openai`, `anthropic`); another LangChain provider still works from `config.yaml` once its package is installed. A plugin's agents (`chat`, `work-tracker`) are chosen the same way, and turning the plugin on again (new settings or an update) keeps the model you chose while that profile exists. A change applies from the next message, without a restart.

## Usage and the monthly budget

Every chat model call is metered: after the call, the tokens the provider reported (input, output, cached input) and, when the profile has a `price`, the cost are recorded in `<Fathom home>/usage.sqlite`, with the profile, model, day, thread, agent and request. Embeddings (search) are not counted. An OpenAI-compatible server is asked for its token counts (`stream_options.include_usage`); one that refuses the option still answers, but its calls are not counted. `fathom usage [--month YYYY-MM]` and Settings → Usage show the month by profile and by day.

```yaml
models:
  main: {provider: anthropic, model: claude-sonnet-5-5, price: {input: 3, output: 15, cache_read: 0.3}}   # example figures

budget:
  monthly_usd: 50        # the cap; none by default
  warn_at: 0.8           # share of the cap at which Settings → Usage and fathom usage warn
```

Before each model call, Fathom adds up this month's cost (calendar month, local time). Once it reaches `budget.monthly_usd`, the call is refused with "monthly model budget reached": a chat turn fails with that message (HTTP 429 in the web UI), and a routine ends as `error` (and sends a notice, if notices are set). What the turn already did is kept. Raising or removing the cap, in `config.yaml` or Settings → Usage, applies to the next call without restarting `fathom serve`, and so does a new price. Only profiles with a price count toward the cap; a profile without one is counted in tokens only.

### Token limits and model caps

These limits ask instead of refusing ([F-052](../features/F-052-token-limits.md)): the turn pauses until you choose to go on, let the main agent finish, or stop. None is set by default.

```yaml
models:
  fast: {provider: openai, model: gpt-5-mini, cap: {monthly_usd: 10, monthly_tokens: 5000000}}   # one or both

budget:
  request_tokens: 500000        # one request, all its agents together
  agents:
    librarian: {monthly_tokens: 2000000, request_tokens: 200000}
    orchestrator: {monthly_tokens: 10000000}     # the main agent; general-purpose works too
```

A cap in dollars needs the profile's `price`. An agent's limits are kept here and not in its `agent.yaml`, so a built-in agent can have limits without becoming your own copy; deleting one of your agents removes its limits. Editing a model profile in Settings keeps its cap. `budget.warn_at` also sets when an agent's monthly use is shown as nearly reached.

## Secrets

- Secrets live only in `.env` (mode 0600). `fathom secret set <NAME>` prompts for the value without echoing it; `fathom config show` shows only *set* or *not set*. The web UI follows the same rule: Settings → Keys & models takes a value but only ever shows *set* or *not set*.
- The Fathom home is created with mode 0700; `state.sqlite` (conversation checkpoints) and `audit.jsonl` (the approval audit log) and `turns.jsonl` (the chat turns you started, for the worklog) are created 0600, and so is `web_token` (the web UI's access token, made by the first `fathom serve`; delete it to get a new one).
- Corporate system pages refer to secrets by variable name (`auth: env:CRM_TOKEN`). A page with a secret value in it is refused (`system_check` reports the variable name, never the value), and `fathom systems add` refuses a pasted key instead of a variable name.
- `mcp.json` refers to secrets as `${NAME}` (above).
- No command prints a secret value, and secret values are replaced with `***` in tool results that come back from MCP servers and `http_request`.

## Monitoring

`tracing:` in `config.yaml` (`TracingCfg`, [F-051](../features/F-051-monitoring.md)) sends agent runs to LangSmith. Settings → Monitoring and `fathom monitoring` change it; it is read again at every turn.

| Field | Meaning | Default |
|---|---|---|
| `enabled` | send agent runs. The only switch: LangSmith's own environment variables are ignored | `false` |
| `endpoint` | the API address: `https://eu.api.smith.langchain.com` for the EU, or your own server's (it ends in `/api/v1`). `https` only, `http` for this computer; no user name, key or query | `https://api.smith.langchain.com` |
| `project` | the LangSmith project runs go to | `fathom` |
| `api_key_env` | the name of the secret that holds the API key. Without the key nothing is sent | `LANGSMITH_API_KEY` |
| `workspace_id` | only for a key of a whole organisation | none |
| `content` | `true`: steps with their text (prompts, replies, tool data). `false`: names, times, token counts and error types only | `true` |

## Meeting prep notices

Before each meeting on today's calendar (the agenda cache, see [F-007](../features/F-007-email-calendar.md#meeting-prep)), `fathom serve` sends one notice through `notify:`. It checks every minute (one small file read), on its own thread, so a long routine run or a backup push never delays it. **No model is called.** `prep:` in `config.yaml` (`PrepCfg`) has:

| Field | Meaning | Default |
|---|---|---|
| `enabled` | send prep notices. Nothing is sent, and no check runs, until `notify:` has a `url` or `url_env` | `true` |
| `minutes_before` | how long before the start (1 to 120) | `10` |
| `details` | `true`: the notice names the meeting and up to three attendees. `false`: it says only "a meeting starts in 5 min (14:00)" | `false` |

The notice goes to whatever `notify:` points at (ntfy, Slack, ...) and shows on a lock screen, which is why it names nothing by default. It is sent whatever `notify.when` says. Each event is announced once a day (`<Fathom home>/prep-state.json`); one that could not be delivered is tried again on the next check while the meeting has not started. The prep itself is on the Today screen (**Prep** under each event, open by itself when the meeting is that close) and in `fathom prep`. The web UI also shows a browser notification at the same time when Settings → Appearance → Notifications is on and Today is open.


## Repositories as sources

`code.repos` binds local clones of the repositories you work on ([F-026](../features/F-026-code-sources.md)). Each entry, named by a lowercase slug, has `path` (the clone; Fathom only reads it with git), `platform` (the platform page it belongs to), `branch` (default: the clone's HEAD) and `url` (an `https://` address on the code host, without a user name or token, used for links to files at the commit). `fathom code add` writes an entry after checking the clone; `fathom code remove` takes it out (the pages stay). `code.schedule` is a crontab on which `fathom serve` syncs every repository; leave it out to sync by hand with `fathom code sync`. The last commit read is kept in `<home>/code/<name>.json`.

## Integration plugins

`plugins:` in `config.yaml` lists the integration plugins that are on, with their settings ([F-019](../features/F-019-integration-plugins.md)):

```yaml
plugins:
  work-tracker: {issues: tracker, wiki: wiki}   # names of your MCP servers
  chat: {server: chat}
```

Do not edit it by hand: `fathom plugins enable|disable` and Settings → Integrations keep it in step with the rules in `approvals.yaml` and the agents the plugin installs.

## Web address

`web.host` must be a loopback address (`127.0.0.1`, `localhost` or `::1`): Fathom answers only the computer it runs on ([ADR-0017](../decisions/0017-local-only-web-server.md)). Any other value stops `fathom serve` with an error, `fathom service install` refuses it, and `fathom doctor` fails it. Every request is also checked: its caller must be a loopback address and its `Host` header `localhost`, `127.0.0.1` or `[::1]`; anything else gets `403`, even with the token. In the Docker image (`FATHOM_CONTAINER=1`) `serve` listens on `0.0.0.0` and `compose.yaml` publishes the port on the host's `127.0.0.1` only.

## Capture from email

`mail_capture:` (`MailCaptureCfg`, [F-037](../features/F-037-mail-capture.md)) turns tagged mails you send yourself into captures, with no model call:

| Key | Default | What |
|---|---|---|
| `enabled` | `false` | `fathom serve` checks the mailbox on `schedule` |
| `tag` | `"[fathom]"` | found anywhere in the subject, any case; needs a letter or digit, no quotes. A tag that ends in a bracket also has typed forms, the kind's word before the bracket: `[fathom task]`, `[fathom idea]`, `[fathom note]`, `[fathom log]` ([F-040](../features/F-040-typed-subject-tags.md)) |
| `safe_senders` | `[]` | the only addresses a capture is taken from (stored lower case); empty: nothing is captured |
| `schedule` | `"*/10 * * * *"` | crontab |
| `first_days` | `2` | how far back the first check looks (1 to 30) |
| `review` | `false` | captures wait in Waiting for you to be accepted, edited or rejected before they are filed ([F-039](../features/F-039-capture-review.md)); queue in `<home>/capture_pending.json` (0600) |
| `attachments` | `false` | keep a captured mail's files in the vault as received files, linked from the capture ([F-041](../features/F-041-mail-attachments.md)) |
| `attachment_max_mb` | `10` | the largest file kept (1 to 25 MB); at most 5 files a mail |
| `attachment_types` | pdf, docx, xlsx, pptx, csv, txt, md, json, png, jpg, jpeg, gif, eml | the file types kept (lower case, no dot) |
| `calendar` | unset | where calendar capture adds events ([F-038](../features/F-038-calendar-capture.md)): `server` (any server in `mcp.json`), `tool` (the one that creates an event) and `args` with `{subject}`, `{start}`/`{end}` (local), `{start_utc}`/`{end_utc}`, `{start_iso}`/`{end_iso}` and `{minutes}` filled in (a lone placeholder keeps its type). Unset: events wait until a calendar is connected |
| `source` | unset | any MCP server in `mcp.json` that lists mail: `server`, `tool`, `args` (`{word}`, `{since}`, `{since_slash}`, `{since_iso}` are filled in), and dotted paths into its JSON reply: `items` (`.` for a bare list), `id`, `subject` and `from`, all required, and `received` and `body` when the reply has them; for files (F-041), `has_attachments` (a path to a true/false flag) and `attachments`: `tool` and `args` (`{id}` is the mail's id) that list a mail's files, `items`, `id`, `name`, `size`, `inline` paths, and `download` (the download tool's argument, `{id}` and `{attachment}` filled in) with `download_tool: {tool, arg, content}` (else the `downloads:` entry for that server); or `from_item` (the files are in the mail itself) with `bytes` (base64). Unset: nothing is read |

It reads mail from `source`; in dummy mode from the dummy mailbox, `dummy-mailbox.json` (0600). Seen mails are kept as hashes in `<home>/mail-capture.json` (0600), with the last 20 results for Settings.
