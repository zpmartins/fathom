# ADR-0018: Fathom names no outside service; connections say which MCP server does which job

- **Status:** Accepted
- **Date:** 2026-12-24
- **Amends:** [ADR-0014](0014-integrations-as-plugins.md) (the part that gave each service its own plugin)

## Context
ADR-0014 kept vendor names out of core code, but not out of Fathom: 0.1.0 shipped plugins for named mail, chat, issue and wiki services, and features such as two-way to-dos and status publishing carried a service's name in their settings, screens and commands. Anyone with other tools saw features that seemed not to be for them. So the explicit integrations are removed (2026-12-24): every integration relies on MCP servers, and everything is platform independent.

## Decision
- **No outside work service is named anywhere in Fathom**: not in code, settings, commands, agents, prompts, screens or the living documentation. `tests/test_plugins.py` checks the source.
- **The owner connects any MCP server** (Settings → MCP servers, `mcp.json`). Agents use it through the per-tool settings of [ADR-0016](0016-mcp-tool-settings-and-human-only-settings.md).
- **A connection says which server and tools do a job.** Fathom calls a tool itself, with no model, for six jobs: read mail to capture, add a calendar event, read and move an issue, publish a status page, fetch a received file, send a drafted reply. For each one `config.yaml` holds the server, the tool, its arguments as a template, and where each answer is in the JSON reply (a dotted path). `core/connections.py` lists the jobs; Settings → Integrations → **Connections** edits them. Nothing is guessed: there are no defaults that fit one service.
- **Plugins stay, for agents.** A shipped plugin brings an agent and approval rules for a *kind* of tool (`chat`, `work-tracker`, `code`), and asks which of your MCP servers to use.

## Alternatives considered
- **Keep the named plugins as optional presets:** quicker for users of those services, but keeps their names, their tool names and their upkeep in Fathom, which is what this decision removes.
- **Let a model work out the tools:** no set-up, but a model would then read every mail and choose every write; these jobs are safe because plain code does them.
- **Discover the shape by calling the server:** a trial call can change something outside, and a guess that is nearly right loses data quietly.

## Consequences
- Setting up a job takes more steps than turning on a preset: you need the tool's arguments and the shape of its reply. The [connections guide](../guide/connections.md) shows how to find them.
- A new service needs no change to Fathom.
- A home from 0.1.0 is converted on the first `fathom` command (`core/upgrade.py`, with the old plugins' tool names in `resources/upgrade/from-0.1.0.yaml`). Those two files are the only places that still name the old services, and can be deleted once nobody upgrades from 0.1.0.
- Records of the past (the 0.1.0 changelog, older decisions, plans and history) keep the names they were written with.
