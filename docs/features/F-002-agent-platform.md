# F-002: Agent platform and extensibility

| | |
|---|---|
| **Status** | In progress |
| **Phase** | 1 |
| **Depends on** | none |
| **Decisions** | [ADR-0002](../decisions/0002-deep-agents.md) |

## Summary
An orchestrator agent that talks to the user and delegates to specialised agents. Each specialised agent is defined by a folder, so new agents can be added at any time without changing code.

## Why
The owner expects new kinds of tasks to keep appearing. Adding an agent for each one has to be cheap and safe. (Principle 5.)

## User stories
- As the owner, I talk to one assistant, and it uses the right specialist for each job.
- As the owner, I create a new agent from a template, give it a prompt and tools, and it's available straight away.
- As the owner, I disable an agent without deleting it.

## Behaviour
- The orchestrator is a Deep Agents main agent with:
  - memory: `AGENTS.md`
  - skills
  - the tools `ask_user`, `search_wiki` and graph tools
  - a `task` tool for delegating to subagents
- The registry discovers the agent folders and builds the subagents, as described in the [agent contract](../architecture/agent-contract.md).
- **Questions to the user:**
  1. A subagent puts its questions in its report.
  2. The orchestrator asks them through `ask_user`, which is a LangGraph interrupt.
  3. The orchestrator delegates again, with the answers.
- A broken agent folder is skipped with a clear error. The other agents keep working.
- Conversation threads are persisted with a checkpointer, so a conversation interrupted by an approval can be resumed later.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom chat`, `fathom agents list`, `fathom agents new` (and `import`, `export`, `copy`: [F-022](F-022-easy-agents.md)), `fathom agents test <name> "<task>"` |
| Web UI | Chat; Settings → Agents (list, edit (including the agent's model, or the default), enable/disable, duplicate, export; **New agent** drafts one from a sentence, a template, a chat draft or an imported file, for review on one screen: [F-022](F-022-easy-agents.md)). No test console yet: use `fathom agents test`. |
| MCP | `run_agent`; any agent with `mcp_expose: true` (agents group) |

## What it touches
- **Agents:** the orchestrator and the registry, plus the built-in agent folders.
- **Configuration:** `orchestrator.model` (the default model), `orchestrator.agents_dirs`; an agent's own `model:` in `agent.yaml` (`fathom agents model <agent> <profile>`).

## Acceptance criteria
- [x] Adding a valid folder under an agents directory makes the agent available after a reload, with no code change.
- [x] An invalid `agent.yaml` produces a readable error and does not stop the other agents.
- [x] `fathom new-agent foo` creates a template that passes validation.
- [x] A subagent's `## Questions` reach the user and the answers are passed back to it, as shown by an end-to-end test with a fake model.
