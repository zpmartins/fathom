# F-022: Creating and sharing agents easily

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 2 |
| **Depends on** | F-002, F-011, F-013, F-015, F-019 |
| **Decisions** | — |

## Summary
A new agent starts from a sentence. The owner says what it should do, in plain words ("every Friday at 4pm, write release notes from closed tickets"), and Fathom drafts the whole agent: name, routing description, tools, the MCP servers and systems it needs, the instructions (`prompt.md`), a schedule, and the approval rules it would want. The owner reviews the draft on one screen and presses **Create**. The same draft comes from a template, from the orchestrator in chat, or from the model on request. Agents also travel: export one as a file, import (register) one someone shared or one kept in a folder of its own, and duplicate any agent, built-in or plugin ones included, as your own.

## Why
Making an agent used to need the agent contract in your head: valid names, which tool keys exist, how an MCP server is named, how a routine runs an agent, which approval rule to add. The wizard (F-002) helped with the folder but not with the rest, and a schedule or a rule were separate trips to other tabs. Reusing an agent meant copying folders by hand, and `fathom new-agent` could write to a folder Fathom did not read.

## User stories
- As the owner, I describe the agent I want in a sentence, see what Fathom made of it, change what is wrong and create it, schedule and rules included.
- As the owner, I ask in chat for "an agent that watches our issue tracker for blocked tickets each morning", and find the draft waiting for review.
- As the owner, I import an agent a colleague sent me as one file, seeing first what it uses and whether it carries code.
- As the owner, I keep my agents in a git folder and register them with one command.
- As the owner, I duplicate the `librarian` (or a plugin's `chat` agent) to make my own variant without touching the original.

## Behaviour
1. **One draft, one review.** Every start ends in the same draft (`core/agent_kit.py`): `name, description, tools, model, prompt, schedule, task, approvals, notes`. `clean_draft` is the one gate, whoever wrote the draft: a free valid name (a taken one gets `-2`; `orchestrator` and `general-purpose` are reserved), known tools only (`tools.py` never comes from a draft: code is added by hand), an MCP server that is not set up becomes optional (`mcp:<server>?`) with a note, unknown systems and model profiles are dropped with a note, the schedule must be valid standard cron, and approval rules always name this agent, at most 12, never an `allow` for every tool. What it fixes it explains in `notes`.
2. **Plain words, no model** (`draft_from_words`). Read from the sentence: a schedule ("every Friday at 4pm", "each morning", "weekdays at 8:30", "Mondays", "monthly", "every hour"; 09:00 when no time is said), the tool groups it asks for (writing and summarising → `files`; to-dos and follow-ups → `actions`; meetings; initiatives and platforms → `portfolio`; replies → `drafts`; ...), the kinds of service it names (tickets and issues, mail, calendar, chat: each is the server you chose for that job, else the one with that name; and any MCP server named literally) and registered systems. A service that is set up is bound (`mcp:<server>`) with a rule that lets the agent read it without asking; one that is not is bound as optional with a note to add one (Settings → MCP servers). "Read-only", "never send" or "don't change" drop `files` and add a rule that denies the service's writing tools for this agent. The prompt follows the agent contract (job, how you work, `## Report`, `## Never`). Instant and offline.
3. **With the model** (`draft_with_model`, **Draft with AI**, `--ai`): one call to the orchestrator's model, given the tools, MCP servers and systems available here, asked for the same draft as JSON. Its answer goes through `clean_draft`; if the call fails or the answer is not JSON, the plain-words draft comes back with a note saying so. The call is metered like any other (Settings → Usage).
4. **Templates:** Researcher (reads only), Writer, Regular report (Fridays 16:00), Follow-ups, Systems explorer and Blank, each a draft filled with what the agent is about.
5. **From chat:** the orchestrator has a `draft_agent` tool. When the owner asks for a new agent, it saves a draft in `<home>/agent-drafts/<id>.json` (mode 0600, never in the vault) and tells the owner where to review it; it creates nothing and never writes agent files. New homes allow `draft_agent` without asking (it only saves a draft); an existing `approvals.yaml` asks first until the rule is added.
6. **Create** (`create_from_draft`): checks the draft again (a taken name is an error now, since the owner saw it), writes the agent folder in the first `orchestrator.agents_dirs` folder (as Settings → Agents does, adding `agents` to the config when there is none), then a routine of the same name (`<name>-run` if taken) with the schedule whose prompt is the draft's `task` ("Use the <name> agent: ..."), then the rules the owner kept. If the routine or the rules fail, the agent is removed again. The agent is used from the next message; `fathom serve` picks the schedule up at once.
7. **Export** (`core/agent_files.py`): an agent whose folder holds only `agent.yaml` and `prompt.md` exports as one file, `<name>.agent.yaml`: the `agent.yaml` keys, `prompt:` (the form plugins ship their agents in) and `approvals:` (the owner's rules that name the agent). Any other folder exports as `<name>.zip`. A file that holds one of the owner's secret values is refused.
8. **Import (register):** a `.agent.yaml`, a `.zip` (one agent folder, several, or flat), or, from the CLI, a folder on disk (an agent folder or a folder of them). Nothing runs: each agent is loaded as the registry would in a scratch folder first, then moved in whole. Checked: at most 40 files, 512 KB each, 2 MB per agent; zip members with absolute or `..` paths and links are refused, dot files and `__pycache__` are skipped. Python code (`tools.py`, any `.py`) needs an explicit "I trust this code" (`--allow-code`). A name you have needs **replace** (or another name); a name a plugin owns is refused (import it under another name); a name from another agents folder is changed there. An unknown model profile is dropped (the default is used) and unknown MCP servers and systems are reported. The rules a file carries are added only when asked (`--with-approvals`), always for this agent alone.
9. **Duplicate** (`copy_agent`): any agent, built-in or a plugin's included, becomes a new agent of your own (the plugin marker is not copied), with its approval rules copied to the new name.
10. **Plugin agents stay plugins.** Settings → Agents marks them (`plugin` in `GET /api/settings/agents`) and offers no Delete: turning the plugin off removes them (F-019).

## Interfaces
| Interface | What the user does |
|---|---|
| Web UI | Settings → Agents → **New agent**: **Describe it** (a sentence, then **Draft it** or **Draft with AI**; examples to start from), **Or start from a template**, **Drafted in chat** (Review, Discard), or **Import a file** (preview with tools, files, code, conflicts and rules; Import as, Replace, I trust this code, Add its approval rules). **Review the new agent**: notes, name (the prompt and task follow a rename), model, description, tools, **Run it on a schedule** (cron and what each run asks), approval rules to keep, the instructions, **Create agent**. In each agent: **Duplicate** and **Export** |
| API | `GET /api/settings/agent-kit/templates`; `POST .../draft` (`{text, ai}` or `{template, about, name}`); `POST .../create` (`{draft, draft_id}`); `GET .../drafts`, `DELETE .../drafts/{id}`; `POST .../import?filename=&name=&replace=&allow_code=&with_approvals=&dry_run=` (the file as the body); `GET .../export/{name}[?zip=true]`; `POST .../copy` (`{source, name}`) |
| CLI | `fathom agents new [NAME] [-d "what it does"] [-t TEMPLATE] [--ai] [--from-draft ID] [--no-schedule] [--no-approvals] [-y]`, `fathom agents templates`, `fathom agents drafts [--discard ID]`, `fathom agents import PATH [--name] [--replace] [--allow-code] [--with-approvals] [--dry-run]`, `fathom agents export NAME [-o PATH] [--zip]`, `fathom agents copy SOURCE NAME`. `fathom agents new NAME` alone scaffolds the folder template to fill in by hand; `fathom new-agent NAME` (hidden, older form) does the same in your agents folder |
| Chat | "Make me an agent that ..." → the orchestrator calls `draft_agent` |

## What it touches
- **Code:** `core/agent_kit.py`, `core/agent_files.py`, `core/tools.py` (`draft_agent`), `core/settings.py` (`plugin` field), `web/agent_kit_api.py`, `cli/app.py`; web `screens/settings/AgentCreate.tsx`, `agentTools.tsx`, `Agents.tsx`.
- **Files:** `<agents dir>/<name>/`, `<home>/routines/<name>.md` and `routines:` in `config.yaml`, `approvals.yaml`, `<home>/agent-drafts/`.
- **Resources:** `orchestrator.md` (New agents), default `approvals.yaml` (`draft_agent` allowed).

## Acceptance criteria
- [x] "Every Friday at 4pm, write release notes from closed tickets" drafts `release-notes` with `files`, `search`, `graph`, optional `mcp:issues?`, `0 16 * * 5` and a read rule for this agent, offline.
- [x] Creating it writes a loadable agent, a routine with that schedule and the rule; a failing routine leaves no agent behind.
- [x] A model's draft is checked like any other (no `tools.py`, no allow-everything rule); a failing model falls back to the plain-words draft.
- [x] `draft_agent` in chat saves a draft (0600) and creates no agent.
- [x] Export → import round trip under a new name, with rules only when asked; code needs consent; unsafe zip paths and links are refused; a plugin's name is refused.
- [x] Duplicating a built-in copies its rules to the new name.
- [x] Web: describe → review → create, and duplicate, in a browser against `fathom serve` (Playwright).

## Not built
- A test console for a draft before creating it (use `fathom agents test` after).
- Registering a folder in place without copying it (add it to `orchestrator.agents_dirs` in `config.yaml`, which Fathom reads as before).
