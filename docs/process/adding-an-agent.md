# Adding an agent

Use this when a new *kind of task* comes up, for example "track supplier contracts" or "prepare board reports". **No core code changes.** The full specification is in the [agent contract](../architecture/agent-contract.md).

## Steps

1. **Create it**
   - Web UI: Settings → Agents → **New agent**: say what it should do in a sentence (or pick a template) and review the draft: name, description, tools, instructions, schedule and approval rules, all filled in for you ([F-022](../features/F-022-easy-agents.md)).
   - CLI: `fathom agents new -d "track supplier contracts and their renewal dates"` (or `fathom agents new supplier-contracts -t writer`).
   - From a file someone shared: **Import a file** in the same panel, or `fathom agents import <file|folder>`.

   Each creates `agents/supplier-contracts/` with `agent.yaml` and `prompt.md` in the first folder of `orchestrator.agents_dirs` (`<Fathom home>/agents/`, `~/.fathom/agents/` by default), so your agents stay separate from the built-in ones. The steps below are what the draft fills in; check them, or write them by hand in the folder. The default config already searches that folder (`orchestrator.agents_dirs: [agents]`, relative to the Fathom home); add any other folder you use. `fathom agents list` shows what was found, including any agent that failed validation.

2. **Describe when to use it.** Write the `description` in `agent.yaml`. The orchestrator decides when to use the agent from this text alone, so be specific about what it handles *and what it doesn't*.

3. **Write the prompt** in `prompt.md`. Cover:
   - its job and the outcome expected
   - which wiki pages it reads and writes, following `AGENTS.md`
   - what goes in its final report, including a `## Questions` section for anything it needs from you
   - what it must never do

4. **Give it tools.** List only what it needs in `tools:`. Options are `files` (needed to write, edit or delete vault files; reading is always allowed), `search`, `graph`, `actions`, `portfolio`, `contacts`, `meetings`, `notes` (working notes), `systems` (`system_check`, `list_systems`), `drafts` (`draft_reply`: save a reply for the owner to review instead of sending it), `save_source`, `lint`, `tools.py` (loads the functions from its own `tools.py`; without this entry the file is ignored), and:
   - `mcp:<server>[/<glob>][?]`: the tools of an MCP server from `mcp.json`, optionally only those matching the glob; `?` makes the server optional, so the agent still loads when it is missing or down. Check the server with `fathom mcp-servers test`.
   - `system:<name>` or `system:*`: a registered corporate system (`fathom systems add`), or all of them. Under `system:*`, a web system without a `chrome-devtools` server and a system whose MCP server is down are skipped.

   The exact rules are in the [agent contract](../architecture/agent-contract.md).

5. **Decide its approvals.** Check what its tools will do:
   - `fathom approvals tools --agent supplier-contracts` lists every tool it can use, with its decision
   - `fathom approvals explain <tool> --agent supplier-contracts`

   Add rules for this agent in `approvals.yaml` (or `fathom approvals set <tool> <allow|ask|deny> --source <builtin|mcp:<server>|system:<name>> --agent supplier-contracts`); or edit the rules in Settings → Approvals in the web UI. Unknown tools already default to `ask`.

6. **Optional:**
   - `skills/` for reusable how-tos specific to this agent (not mounted yet: every agent sees all shared skills)
   - `mcp_expose: true` to offer the agent to other tools through Fathom's MCP server (Settings → Agents → **Offer to other tools** does the same): with `agents` in `mcp_server.expose`, a client of `/mcp` in `fathom serve` reaches it with `run_agent` or `agent_<name>` ([F-012](../features/F-012-mcp-server.md))
   - a routine (`<Fathom home>/routines/<name>.md`) that asks for it, run with `fathom run <name>` or on a schedule under `fathom serve` (see [configuration](../architecture/configuration.md#routines))

7. **Test it**
   - CLI: `fathom agents test supplier-contracts "<a realistic task>"`
   - Web UI: no Test button yet; ask for the task in Chat.

   Check the pages it wrote in the web UI's History (Activity) screen: click the commit to see each file's diff, and **Undo this change** if it went wrong. Or use `git log -p` in the vault.

8. **Document it.** If the agent is a product feature (built in, shipped to everyone), give it a feature spec (see [adding a feature](adding-a-feature.md)) and list it in the agent contract's built-in table. If it adds a tool, add a default rule for it in `defaults/approvals.yaml`. A personal agent needs nothing beyond its own `README.md`.

## Example `agent.yaml`

```yaml
name: supplier-contracts
description: >
  Tracks supplier contracts: renewal dates, obligations, owners. Use for questions
  or updates about suppliers and contracts. Not for purchase orders.
model: main
tools: [files, search, save_source, system:procurement]
skills: [page-conventions]
mcp_expose: false
```
