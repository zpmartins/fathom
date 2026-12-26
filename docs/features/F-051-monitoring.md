# F-051: Monitoring agent runs in LangSmith

| | |
|---|---|
| **Status** | Shipped (live check open: the owner connects a real LangSmith account) |
| **Phase** | 4 (real use) |
| **Depends on** | F-002, F-011, F-014, F-033 |
| **Decisions** | [ADR-0020](../decisions/0020-optional-langsmith-monitoring.md) |

## Summary
Turn on **Settings → Monitoring** and every agent run appears in LangSmith step by step: which agent, model and tool ran, what went in and came out, how long it took, tokens and errors. It is off until you turn it on, and Fathom works the same without it.

## Why
Fathom's agents already run on LangChain, LangGraph and Deep Agents, which can report their steps to LangSmith. When an answer is wrong, the owner can see which step went wrong. Evaluations of the agents will send their runs the same way.

## User stories
- As the owner, I want to follow what the agents did in one run, so that I can see why an answer came out as it did.
- As the owner, I want to know exactly what leaves my computer before I turn this on.

## Behaviour

```mermaid
flowchart LR
  T["a turn, routine, workflow,<br/>dry run or image description"] --> Q{"monitoring on?<br/>(read at each turn)"}
  Q -- "no, dummy mode or no key" --> N["nothing is sent"]
  Q -- yes --> M["known secrets masked"]
  M --> C{"What to send"}
  C -- "steps with their text" --> L["LangSmith: US, EU<br/>or your own server"]
  C -- "steps only" --> S["names, times, token counts,<br/>error types"] --> L
```

- **Off by default, and only this setting counts.** `LANGSMITH_TRACING` or `LANGCHAIN_TRACING_V2` in the shell never turns it on, and `LANGSMITH_ENDPOINT` or `LANGSMITH_RUNS_ENDPOINTS` never redirects or copies runs.
- **The notice** beside the switch, and before `fathom monitoring on` does anything, says what is sent and to which address.
- **What is sent, with text** (the default once on): your messages, the agents' instructions, replies, tool arguments and results, images given to a model. That includes vault and mail text.
- **Steps only, no text:** agent, model and tool names, times, token counts, the conversation's id and the type of an error (`ValueError`, not its message).
- **Secrets** are masked in both: every value Fathom masks elsewhere (`core/redaction.py`), also where it is escaped inside JSON.
- **Changes apply from the next turn**, in an open chat and in a running `fathom serve` too. Turning it off drops what was not sent yet; runs already sent stay in LangSmith until deleted there.
- **LangSmith being down never matters to a turn.** Runs are sent in the background; the log gets one line. A command that ends right after its last turn may wait up to about fifteen seconds for a server that accepts connections and then hangs.
- **Dummy mode** and Fathom's own tests send nothing.

## Interfaces
| Interface | What the user does |
|---|---|
| Web UI | Settings → Monitoring: on/off, what to send, where, project, workspace id, API key (write-only), **Test the key** |
| CLI | `fathom monitoring status`, `on [--eu / --endpoint URL] [--project P] [--workspace ID] [--no-text]`, `off`, `test` |
| Setup check | A **Monitoring** line; `fathom doctor --connect` also asks LangSmith whether it accepts the key |
| MCP | none: only the owner changes settings |

## What it touches
- **Vault, agents, approvals:** nothing.
- **Configuration:** `tracing:` in `config.yaml` ([configuration](../architecture/configuration.md#monitoring)); the key is a secret, `LANGSMITH_API_KEY` unless `api_key_env` names another.
- **Code:** `core/tracing.py`. `traced(home)` wraps each model run; `client_for(home)` gives the masking client, which evaluations should send through.

## Acceptance criteria
- [x] Nothing is sent by default, with LangSmith's variables set in the shell, in dummy mode, or without a key.
- [x] A run is sent with its text and every known secret masked.
- [x] Steps only: no message, prompt, tool argument, result or error text is in any request.
- [x] Runs go only to the address set.
- [x] A server that is down or answers with errors fails no turn.
- [x] Turning it off reaches an open session at its next turn.
- [ ] The owner sees a real run in LangSmith.

## Out of scope
Datasets, scores and feedback (the agent evaluations), links from a chat to its run, other monitoring services.

## Tests
`tests/test_tracing.py` (a server on loopback stands in for LangSmith), `web/src/test/monitoring.test.tsx`, a browser check in `web/e2e/screens.spec.ts`.
