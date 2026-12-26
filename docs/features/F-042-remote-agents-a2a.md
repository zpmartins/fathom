# F-042: Remote agents over A2A

| | |
|---|---|
| **Status** | Shipped (live check open) |
| **Phase** | 5 (bigger bets) |
| **Depends on** | F-043 (agent workflows), F-044 (outside-content guard), F-013 (approval policy), F-045 (agent dry run) |
| **Decisions** | ADR-0017 (local-only web server: calls go out only) |

## Summary
Fathom can hand a task to a **remote agent**: an agent that runs somewhere else and speaks the [Agent2Agent (A2A) protocol](https://a2a-protocol.org/). The owner lists each remote agent in Settings → Agents → **Remote agents** with the usual **Run / Ask me / Block** setting. Fathom's main agent can then ask a listed agent in chat, and a workflow can have a **remote agent step**.

**Trust model:** only agents the owner lists can be called. Each one has its own Run / Ask me / Block setting, and a setting that is not set asks, as every MCP tool does. "Always allow" on a prompt sets that agent to Run.

![Settings → Agents → Remote agents](../guide/images/remote-agents/1-settings-light.png)

## Why
Some work belongs to agents Fathom doesn't run: a research partner's agent, a travel desk, a team's own agent. Handing them a task from chat or from a workflow saves copying text between tools, and the owner still decides what leaves.

## User stories
- As the owner, I list my research partner's agent and set it to Ask me; when Fathom wants to ask it something, I see the exact message first.
- As the owner, I draw a workflow whose first step asks the partner agent about a market, and whose next steps write and file a brief.
- As the owner, I block an agent I no longer trust, and nothing more goes to it.

## Behaviour

```mermaid
flowchart LR
  chat["Chat: Fathom's main agent"] -->|ask_remote_agent| gate{"Its setting<br/>Run / Ask me / Block<br/>(not set: asks)"}
  wf["Workflow: remote step"] --> gate
  gate -- "Run, or you approve" --> send["A2A SendMessage<br/>https, outbound only"]
  gate -- "Block" --> no["Nothing is sent"]
  send --> reply["The answer: outside content<br/>(later outbound calls ask)"]
```

**Listing an agent.** The owner gives:

- a name;
- the address of the agent's Agent Card, or its base `https://` address, where Fathom reads `/.well-known/agent-card.json`;
- what the agent is for;
- optionally, the *name* of a secret that holds its bearer token.

The token itself stays in `.env` like every other key. **Check** reads the card (its name, description, skills and JSON-RPC address) and sends no task.

**Calls go out only.** Nothing in Fathom listens for remote agents (ADR-0017). A call sends one text message with A2A `SendMessage` (JSON-RPC, protocol 1.0) and waits for the answer. An agent whose card offers only the older 0.3 interface gets `message/send`. The answer's text comes back, from the task's artifacts or from its message. An agent that needs more ("input required") or a sign-in says so in the answer; it is not a success.

**Safety rules.**

- **https only.** The address must use `https://`. Plain `http://` works only for this machine (`localhost`, `127.0.0.1`), for testing.
- **No redirects.** A redirect is refused rather than followed.
- **No forwarded tokens.** The card must name an address on the same host as the one the owner listed, so a card can't send the token elsewhere.
- **No credentials in the address.** Answers over 2 MB are refused, and text over 20,000 characters is cut.

**The guard.** A remote agent's answer is outside content: the conversation is marked "remote agent <name>" ([F-044](F-044-outside-content-guard.md)), so anything later in it that sends or changes things outside the vault asks. Sending to a remote agent always counts as acting outside, so a conversation that has already read outside content asks before sending, even when the agent is set to Run.

**In chat.** Fathom's main agent gets one tool, `ask_remote_agent(agent, message)`, when at least one remote agent is listed. Its description lists the agents and what they are for. An Ask me call waits in Waiting for you like any tool.

**In a workflow.** A remote step names a listed agent and a message (with `{{input}}` and `{{step}}` placeholders like any step). Its setting decides:

- **Run** sends the message.
- **Not set** or **Ask me** stops the run and shows the exact message, with **Send** and **Stop here**, on the run and in Waiting for you.
- **Run** also asks when an earlier step read outside content.
- **Block** fails the step and says why.

The answer feeds the next step, and that step is marked as having read outside content. A dry run sends nothing and says what a real run would do.

![A run waiting before it sends to a remote agent](../guide/images/remote-agents/2-waiting-light.png)

![A remote agent step in the workflow editor](../guide/images/remote-agents/3-workflow-step-light.png)

**Dummy mode** sends nothing: Check shows a placeholder card and a call answers "(dummy) The remote agent … would get: …".

## Where things are

| What | Where |
|---|---|
| The list | `<home>/remote_agents.json` (0600): settings, so agents can't read or change it (ADR-0016) |
| Tokens | `.env`, named by the agent's `token` (Settings → Keys, or `fathom secret set NAME`) |
| Code | `core/remote_agents.py` (list, card, A2A client, decision), `approval_middleware.py` (`remote:<name>` sources), `outside_content.py`, `factory.py` (the tool), `workflows.py` (remote steps), `web/remote_agents_api.py`, `cli/remote_agents.py`, `web/src/screens/settings/RemoteAgents.tsx` |
| API | `GET /api/settings/remote-agents`, `PUT`/`DELETE /api/settings/remote-agents/{name}`, `PUT …/{name}/permission`, `POST …/{name}/check` |

## Command line

```bash
fathom remote-agents add partner-research https://agents.partner.example \
    -d "Market facts" --token PARTNER_AGENT_TOKEN
fathom remote-agents check partner-research      # reads its Agent Card only
fathom remote-agents set partner-research ask    # run, ask, block or unset
fathom remote-agents ask partner-research "What changed in cold-chain logistics?"
fathom remote-agents list
fathom remote-agents remove partner-research
```

## Acceptance criteria
- [x] Only listed agents can be called; each has Run / Ask me / Block; unset asks; "always allow" sets Run; Block sends nothing.
- [x] https only (http for this machine), no redirects, the card can't move the address to another host, tokens only from secrets.
- [x] A2A 1.0 `SendMessage` and 0.3 `message/send`; tasks, messages, input-required and errors are read.
- [x] The answer marks the conversation as outside content; sending asks once outside content was read.
- [x] Workflows have a remote step that asks before sending unless set to Run, and passes the guard on.
- [x] Settings → Agents → Remote agents, `fathom remote-agents`, dummy mode.
- [ ] Owner live check: list a real A2A agent (for example a sample from the A2A project running on this machine), Check it, and ask it something.

## Not in this first cut
- Streaming answers, files and structured data parts in what is sent, tasks that go on over several turns (a "needs more from you" answer ends the call), push notifications, OAuth sign-in flows.
- Fathom as an A2A server: other agents calling Fathom is item 15 (MCP), and stays local-only.
