# Commands

The commands you are most likely to need, in one list. For recipes that show what you see, read [daily use](daily-use.md). `fathom --help` lists every command, and `fathom <command> --help` its options.

If you run Fathom from its code folder, type `uv run fathom ...`.

## The main ones

```bash
fathom init --vault ~/Knowledge                       # create ~/.fathom/config.yaml and the vault (a git repo)
fathom setup                                          # choose your model: any OpenAI-compatible server, Anthropic, OpenAI or a local one
fathom ingest path/to/notes.md                        # copy into raw/docs/ and have the librarian build wiki pages
fathom import notes ~/Obsidian/Work --dry-run         # bring in an Obsidian, Notion or Markdown archive; then: fathom import continue
fathom import notes ~/Obsidian/Work --again merge   # imported before: merge, duplicate or replace (it asks if you leave this out)
fathom ask "What do we know about Atlas?"
fathom chat                                           # interactive; answer approval prompts with a/r/e/A/D
fathom search "budget cut"                            # search by meaning and keyword (fathom reindex rebuilds the index)
fathom meeting start "Atlas steering"                 # type comments; /end seals; then: fathom meeting review <id>
fathom actions                                        # what needs attention; fathom actions done <id> ticks one off
fathom graph                                          # rebuild graph/graph.json and graph/network.html
fathom mcp-servers test                               # check the servers in ~/.fathom/mcp.json (tools and decisions)
fathom systems add                                    # register a corporate API, portal or MCP system
fathom run inbox                                      # handle new email, one thread per email
fathom run daily-brief                                # today's calendar, tasks due and what waits for you
fathom agenda                                         # today's calendar events (--refresh reads the calendar first)
fathom capture "Send Ravi the invoice @Ravi by friday"  # a quick to-do (--note for a note; --file files the notes)
fathom log "checked the cutover with Priya of the project Tidepool for 45m"  # a worklog line; fathom worklog --week shows the week
fathom attach "Q4 budget.xlsx" --to atlas --from "Ana Silva"  # keep a file you received with an initiative
fathom serve                                          # routines on their schedules + the web UI (prints its address); Ctrl+C stops it once running work ends, twice quits at once
fathom digest                                         # what changed this week: tasks, statuses, pages (no model; --save keeps it in wiki/digests/)
fathom usage                                          # this month's model calls, tokens and cost (prices and a monthly cap: Settings → Usage)
fathom agents limit librarian --month 2m              # ask me when an agent has used this many tokens (--request: per request; no agent: every request)
fathom monitoring status                              # are agent runs sent to LangSmith? (on, off, test; off by default)
fathom notify test                                    # check the notice a waiting or failed routine sends (notify: in config.yaml)
fathom backup run                                     # push the vault to a private git remote (backup: in config.yaml; nightly under serve)
fathom mcp                                            # Fathom's read tools for an MCP client, over stdio (fathom mcp token: for /mcp)
```

## Look closer

- `fathom lint`: wiki health check
- `fathom initiatives` / `fathom initiative <name>`: the open initiatives (`--all` includes closed ones) and one initiative's page with its problems
- `fathom platforms` / `fathom platform <name>`: the platforms and one platform's page with its problems
- `fathom communities` / `fathom community <name>`: the communities (guilds, forums; `--all` includes closed ones) and one community's page with its problems
- `fathom graph --focus <name>`: also print the diagram of one initiative, platform or community
- `fathom people [query]` / `fathom people merge <a> <b>`: contacts
- `fathom approvals list` / `fathom approvals explain <tool>` / `fathom approvals tools`: inspect the approval policy and every tool's decision
- `fathom systems list`: registered corporate systems, and whether each key is set
- `fathom routines list`: routines with their schedule; add your own as `~/.fathom/routines/<name>.md`
- `fathom workflow list`: agent workflows; `run <name>`, `versions <name>` and `restore <name> <version>`, `schedule <name> "<cron>"` and `schedules` ([F-043](../features/F-043-agent-workflows.md))
- `fathom prep [<event>]`: what to know before your next meeting (or a given one), from the vault; `--ai` for an agent-written brief
- `fathom agents list`: list agents; `fathom agents new -d "what it should do"`: draft a new agent from a sentence (tools, schedule, approval rules), review it and create it (`-t <template>`, `--ai`); `fathom agents import|export|copy`: share, register or duplicate one
- `fathom config show` / `fathom config check`: inspect and validate the configuration
- `fathom capture-mail [--dry-run]`: check the mailbox now (any mail MCP server; the dummy mailbox with `--dummy`, filled by `fathom capture-mail send`) for mails tagged `[fathom]` from your safe senders and capture them (Settings → Integrations → Capture from email; [F-037](../features/F-037-mail-capture.md))
- `fathom service install|status|logs|restart|uninstall`: run `fathom serve` at login and restart it after a crash (launchd on macOS, systemd on Linux)
- `fathom serve --dummy` (or `fathom --dummy <command>`, `FATHOM_DUMMY=1`): run with no model and no MCP server; replies are placeholders and `call <tool> {json}` in chat triggers a tool
- `fathom doctor [--connect]`: is everything ready for a real run (keys, models, vault, MCP servers, web build), each problem with its fix; no model is called. `fathom first-run`: your live checks one step at a time, asking before each
- `fathom config models` / `fathom config default-model <profile>` / `fathom agents model <agent> <profile>`: the model profiles, the default model, and one agent's own model

Set `FATHOM_HOME` to use a folder other than `~/.fathom/`.

## Settings in the web UI

In the web UI, **Settings** configures agents (each one's model or the default, tools, prompt, on/off; a built-in is customised as your own copy, which you can reset; a new one is drafted from a sentence or a template and reviewed before it is made; import, export and duplicate), API keys and secrets (write-only) and model profiles with the default model, MCP servers (with a Test button), approval rules, corporate systems, routine schedules and the vault backup, model prices and a monthly budget, monitoring in LangSmith (off by default), notes import, and appearance (theme, notifications, names). Changes are written to the usual files (`config.yaml`, `agents/`, `routines/`, `mcp.json`, `.env`) and apply without a restart (`approvals.yaml` keeps its comments). The sun/moon switch in the top bar flips between light and dark in one click; Settings → Appearance also offers following the system, and five colour themes (Ocean, Forest, Sunset, Twilight, Graphite), each in light and dark.
