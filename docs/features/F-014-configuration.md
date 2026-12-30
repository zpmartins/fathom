# F-014: Configuration (models, MCP servers, secrets)

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 1 (Settings screen in phase 2) |
| **Depends on** | none |
| **Decisions** | [ADR-0004](../decisions/0004-provider-neutral-models.md) |

## Summary
Everything that differs between users or environments is configured, not coded. That includes LLM and embedding providers, the MCP servers Fathom connects to, the vault location, routines and secrets.

## Behaviour
The file shapes and rules are in [configuration](../architecture/configuration.md).

- **Model profiles:** any LangChain provider or OpenAI-compatible endpoint, chosen for each agent; `orchestrator.model` is the default for the orchestrator and every agent without its own. Settings → Keys & models adds, edits and removes profiles and sets the default; Settings → Agents picks each agent's model. See [choosing a model for each agent](../architecture/configuration.md#choosing-a-model-for-each-agent).
- **Setting up a model:** a new home names no provider. `fathom setup` and Settings → Keys & models → **Set up a model** ask where the model runs (any OpenAI-compatible server, Ollama, LM Studio, OpenAI, Anthropic, OpenRouter), its address and key, list the server's models without spending tokens and save the default model. `fathom init` points to it or offers it, `fathom first-run` offers it, and the web UI shows a bar while no model can answer. The wizard never sends a stored key to a new address. See [choose your model](../guide/choose-a-model.md). The search (embedding) model is set up on its own in the same way: `fathom setup --search`, or Settings → **Search model** ([F-010](F-010-vector-search.md)).
- **MCP servers:** `mcp.json` in the standard format, with secrets only as `${NAME}` references resolved from `.env` when a server starts. `fathom mcp-servers test` starts each server and lists its tools with the approval decision for each. `mcp_timeout_s` (default 60) bounds a server's start and each call.
- **Routines:** `routines:` in `config.yaml` gives each routine a cron `schedule` and an `enabled` flag.
- **Secrets:** stored in `.env`, write-only from the UI.
- **Usage and budget:** every chat model call is recorded with its tokens, and its cost when the profile has a `price`; `budget.monthly_usd` caps the month's spend, refusing further model calls once it is reached. Limits per request, agent and model ask instead ([F-052](F-052-token-limits.md)). See [configuration](../architecture/configuration.md#usage-and-the-monthly-budget).
- **Vault backup:** `backup.remote` (a private git repository) and `backup.schedule` push the vault there from `fathom serve`, nightly by default; never a force-push, and an HTTPS token only by secret name (`backup.auth_env`). See [configuration](../architecture/configuration.md#vault-backup).
- **Validation:** every file is checked against a schema before it is saved. A broken file keeps the last valid one active and shows an error.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom setup [--server --url --model --name --no-default --no-check]`, `fathom setup --search`, `fathom config show`, `fathom config check`, `fathom config models`, `fathom config default-model [<profile>]`, `fathom agents model <agent> [<profile>|default]`, `fathom mcp-servers test [name]`, `fathom secret set <NAME>`, `fathom usage [--month]`, `fathom backup run`, `fathom backup status`, `fathom digest` |
| Web UI | Settings → Agents · Keys & models · MCP servers · Approvals · Systems · Schedules (with Backup) · Usage (cost, budget, prices) · Import notes · Appearance |

## Acceptance criteria
- [x] Switching the main profile from Anthropic to an OpenAI-compatible local endpoint needs a config change only.
- [x] A new home asks for no provider's key; the wizard (CLI and web) sets up any OpenAI-compatible server, Anthropic, OpenAI or a local model (`tests/test_model_setup.py`).
- [x] `fathom config check` reports invalid entries with the file and the line.
- [x] No command or endpoint ever prints a secret value.
- [x] `fathom mcp-servers test` lists the tools and decisions without printing secrets (`test_f014_mcp_servers_test_lists_tools_and_decisions_without_secrets`).
- [x] Each agent's model, the default model and the model profiles can be changed from the web UI and the CLI; a profile in use cannot be removed or change kind (`tests/test_model_choice.py`).
- [x] Settings screens in the web UI: agents, keys and models, MCP servers, approvals, systems, schedules and backup, usage, import, appearance ([F-011](F-011-web-ui.md)).
