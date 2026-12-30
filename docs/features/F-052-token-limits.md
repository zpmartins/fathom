# F-052: Token limits and running costs

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 4 |
| **Depends on** | F-002 (agent platform), F-014 (configuration), F-013 (approval policy) |
| **Decisions** | ADR-0004 (provider-neutral models) |

## Summary
Settings → Usage shows what each agent costs. You can limit the tokens of one request, of one agent, and cap one model. When a limit is reached, Fathom pauses and asks you. It never moves the work to another model without your answer.

![An agent's running cost and limits in Settings → Usage](../guide/images/token-limits/1-usage-light.png)

## Why
The monthly budget protects the whole bill, but it does not say which agent spends it, and one request that goes in circles can use up the month. Stopping an agent is not enough either: the main agent could do the work itself, on a model that costs more.

## User stories
- As the owner, I see what each agent costs this month and on which models.
- As the owner, I cap a model where I set it up.
- As the owner, I decide what happens when a limit is reached, before anything runs on a more expensive model.

## Behaviour

| Limit | Counts | Where to set it |
|---|---|---|
| **One request** | one message to Fathom with everything it sets off, all agents together | Settings → Usage → One request |
| **An agent, per month** | all of that agent's calls this month | Settings → Agents, or Settings → Usage → By agent |
| **An agent, per request** | that agent's calls in one request | the same |
| **A model, per month** | all agents on that model, in US dollars, tokens or both | Settings → Keys & models → Edit |

No limit is set by default. Tokens are input plus output, as the provider reports them; cached input counts as input. A month is a calendar month in local time.

```mermaid
flowchart LR
  call["An agent is about to<br/>call its model"] --> check{"A limit<br/>reached?"}
  check -- no --> model["The call is made"]
  check -- yes --> ask["The turn pauses:<br/>Waiting for you"]
  ask -- "Go on" --> model
  ask -- "Let the main agent finish" --> main["The main agent does the work<br/>on its own model"]
  ask -- "Stop here" --> stop["The request ends,<br/>no further model call"]
```

**The question** says which limit was reached, how much is used, and which model the agent runs on with its price. It shows in the chat, in Waiting for you and in the terminal:

- **Go on** gives the same agent more room on the same model: the limit once more for a request, or 10% of a monthly limit from where it stands. Then it asks again.
- **Let the main agent finish** names the main agent's model and price. It is offered only for another agent's limit, and only when no limit stops the main agent too.
- **Stop here** ends the request. What was done is kept, and a new message goes on with a fresh request limit.

![Fathom asks before it goes past a limit](../guide/images/token-limits/2-question-light.png)

**A request** goes on across approvals, questions and a restart. Each step of a workflow, each email the inbox reads and each routine run is a request of its own. A routine that reaches a limit waits for you like any routine that asks.

**Running cost:** each model call is recorded with its agent and request. By agent shows tokens, the largest request (a guide for choosing a limit), the cost and the models used. A model without a price shows tokens only. "No agent" holds image descriptions, agents drafted by the model, and calls from before this feature.

**Edge cases**
- Limits are checked before a call, so the call under way, or several agents at once, can go over.
- A server that reports no token counts is not counted, so no limit can stop it.
- A dry run, and a model call outside a turn, cannot wait for an answer: they are refused with a message.
- `budget.monthly_usd` stays a hard stop: at the budget no model is called until you raise it.
- A cap in dollars needs the model's price.
- The pause is enforced by code. What the main agent does after your answer (do the work itself, or give it back to the same agent when you ask to go on after a stop) is an instruction to its model, like the rest of its prompt.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom usage` (with a table by agent); `fathom agents limit [AGENT] [--month N] [--request N]` (`500k`, `2m`, `none`); limits are answered in the terminal like approvals |
| Web UI | Settings → Usage, Settings → Agents, Settings → Keys & models; the question in Chat and Waiting for you |
| API | `GET /api/usage` (`by_agent`, `largest_request`), `PUT /api/settings/budget` (`request_tokens`), `PUT /api/settings/agents/{name}/limits`, `PUT /api/settings/models/{name}/cap` |
| MCP | a call that reaches a limit answers `waiting_for_owner`, as for an approval; only the owner can answer it |

## What it touches
- **Vault:** nothing.
- **Agents:** every agent gets the `TokenLimits` middleware (`core/limits.py`), checked before each model call.
- **Configuration:** `budget.request_tokens`, `budget.agents.<name>`, `models.<name>.cap` ([configuration](../architecture/configuration.md#token-limits-and-model-caps)); `usage.sqlite` gets an agent and a request for each call.
- **Approvals:** no new tool. Agents cannot change limits, as `config.yaml` is the owner's.

## Acceptance criteria
- [x] Each call is recorded with its agent and request, also for a request that resumes after a restart; an older `usage.sqlite` keeps its rows.
- [x] A limit per request, per agent and per model pauses the turn before the next model call.
- [x] The main agent takes over only after the owner says so, and the question names its model and price.
- [x] Stop calls no model again for that request, and a step approved before the limit runs once.
- [x] A limit changed while Fathom runs applies to the next call.
- [x] The web UI and `fathom usage` show the running cost of each agent.

## Out of scope
- Switching to a cheaper model by itself.
- Estimating a request's cost before it runs.
