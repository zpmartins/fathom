# F-043: Agent workflows as a graph

| | |
|---|---|
| **Status** | Shipped (live check open) |
| **Phase** | 5 (bigger bets) |
| **Depends on** | F-045 (agent dry run), F-044 (outside-content guard), F-013 (approval policy), F-022 (easy agents) |
| **Decisions** | None |

## Summary
The owner draws a **workflow**: a chain of steps where one agent's reply feeds the next. A step is one of three kinds:

- an **agent step** sends a prompt to one of Fathom's agents (or to Fathom itself);
- a **remote agent step** sends a message to a trusted agent elsewhere over A2A ([F-042](F-042-remote-agents-a2a.md)), asking you first unless that agent is set to Run;
- an **approval stop** ("your check", "hold point") waits until the owner says **Go on** or **Stop here**;
- a **branch** picks the next step from words in the reply of the step before it.

Workflows run locally on LangGraph, the graph library Fathom's agents already use. Settings → **Workflows** draws and runs them; `fathom workflow` does the same in a terminal.

## Why
Some work is always the same chain: read a meeting's notes, draft a status update, let the owner read it, file it. Doing it in chat means typing the same three requests and copying replies between them. A workflow keeps the chain, keeps the owner's check in the middle, and every step still follows the owner's tool settings.

## User stories
- As the owner, I draw "status update" once: gather the notes, draft, my check, file. On Friday I type the meeting's name and press Run.
- As the owner, when the notes say a project is blocked, the workflow writes me a note about it and doesn't draft a cheerful update.
- As the owner, I try a new workflow as a dry run first: every agent step runs as a dry run, so nothing is written or sent.

Video: [Workflows](https://zpmartins.github.io/fathom/watch/#6-workflows) (2:58).

## Behaviour

```mermaid
flowchart TD
  start(["Start: Run with an input"]) --> gather["gather: Fathom"]
  gather --> route{"route?"}
  route -- "blocked" --> escalate["escalate: Fathom"]
  route -- "otherwise" --> draft["draft: Fathom"]
  draft --> check{{"check: waits for you"}}
  check -- "go on" --> file["file: Fathom"]
  check -. "stop" .-> end_(["End"])
  escalate --> end_
  file --> end_
```

![A workflow on Settings → Workflows, with its diagram](../guide/images/workflows/1-card-light.png)

**Steps feed each other.** A prompt can name the run's input with `{{input}}` and an earlier agent step's reply with `{{step}}`. With no step named, the step gets the reply of the step before it added below its prompt (the first step gets the input). A reply longer than 8,000 characters is cut where it is passed on.

**Every run ends.** A step can only go to a step below it (or to the end), so a workflow has no loops. At most 20 steps, 6 rules a branch.

**Each agent step is an ordinary turn** on its own conversation, `workflow-<run>-<step>`. Its tools follow the owner's Run / Ask me / Block settings. A tool that asks shows in **Waiting for you** like any other; the run waits, and after the owner answers it, **Continue** on the run goes on. The step conversations stay in the chat list, so the owner can open one and see what the agent did.

**The guard carries over.** The prompt of a step carries earlier replies. If an earlier step read outside content (a mail, a web page, another system), the later step's conversation is marked as having read it too, so anything that sends or changes things outside the vault asks ([F-044](F-044-outside-content-guard.md)). A branch reads a reply, and a reply can be steered by what a mail said, so a branch only ever picks among the steps the owner drew; it never adds one or lets a tool skip its question.

**Approval stops** show the stop's question and the last reply, on the run and in **Waiting for you** (they count in its badge). **Go on** runs the next steps; **Stop here** ends the run. A failed step (the model is down, a budget is reached) can be tried again with **Try again**.

![A run that waits at the owner's check](../guide/images/workflows/2-run-light.png)

**Dry run.** **Dry run** goes through every step as an agent dry run ([F-045](F-045-agent-dry-run.md)): built-in vault reads run, every other call is listed with what a real run would do, approval stops don't wait, and no record is kept. Each step's dry run is judged on its own, so a step after one that read outside content can show "would run" where the real run would ask.

**A run keeps its workflow.** The run stores the workflow as it was when it started, so editing the file does not change a run that waits.

## Drawing a workflow

Settings → **Workflows** → **New workflow** or **Edit**: each step is a card (kind, name, agent, prompt or question, where it goes next), with buttons to move it up or down, and the diagram redraws beside it as you type. A problem (a step that goes back up, a `{{step}}` that runs later, an empty prompt) shows under the diagram and **Save** waits until it is fixed.

![Drawing a workflow](../guide/images/workflows/3-editor-light.png)

The same workflow as a file, `<home>/workflows/status-update.yaml`:

```yaml
description: Turn a meeting's notes into a status update, checked before it goes out
input: Which meeting?
steps:
  - id: gather
    prompt: Read the notes of {{input}} and list the decisions, risks and to-dos.
  - id: route
    branch:
      - contains: blocked
        go: escalate
    otherwise: draft
  - id: escalate
    prompt: Write a short note to the owner about what is blocked and why.
    next: end
  - id: draft
    prompt: Draft a status update for the team from this list.
  - id: check
    approval: Read the draft before it is filed.
  - id: file
    prompt: File the draft as a note on the initiative's page.
```

`agent: <name>` on an agent step sends it to that agent (it must be enabled); without it, Fathom itself answers. `next:` sends a step somewhere other than the step below; a branch uses `otherwise:` instead (default: the step below).

## Command line

```bash
fathom workflow new status-update     # save the example under this name
fathom workflow list
fathom workflow show status-update    # its steps and its Mermaid diagram
fathom workflow check my-flow.yaml [--save]
fathom workflow run status-update "the Kelp weekly sync" [--dry-run] [--json]
fathom workflow continue <run> [--stop]
fathom workflow runs
fathom workflow status <run>
```

## Where things are

| What | Where |
|---|---|
| Workflows | `<home>/workflows/<name>.yaml`: settings, so agents can't read or change them (ADR-0016) |
| Runs | `<home>/workflows.sqlite` (0600): one row per run with its workflow, and the LangGraph checkpoints |
| Step conversations | `state.sqlite`, threads `workflow-<name>-<time>-<id>-<step>` |
| Code | `core/workflows.py`, `web/workflows_api.py`, `cli/workflow.py`, `web/src/screens/settings/Workflows.tsx` |
| API | `GET /api/workflow-runs/waiting` (runs at an approval stop), `GET /api/workflows`, `POST /api/workflows/preview`, `PUT`/`DELETE /api/workflows/{name}`, `POST /api/workflows/{name}/run`, `GET`/`POST /api/workflow-runs/{run}` |

## Acceptance criteria
- [x] A workflow of agent steps, approval stops and branches is checked (names, links forward only, known `{{step}}`s) and drawn as a diagram.
- [x] A run sends each agent step as a turn, passes replies on, and stops at approval stops until Go on or Stop here.
- [x] A tool that asks pauses the run; after it is answered, Continue goes on without sending the step again.
- [x] A step after one that read outside content is marked as having read it.
- [x] A dry run goes through every step with nothing written or sent and keeps no record.
- [x] A failed step can be tried again; a waiting run is not changed by editing the file.
- [x] Settings → Workflows draws, saves, runs and continues workflows; `fathom workflow` does the same.
- [ ] Owner live check: run the example workflow against a real model on the demo vault.

## Not in this first cut
- Steps that run at the same time (parallel branches), loops, and a schedule for a workflow (a routine can ask Fathom to run one later, once item 15 gives agents a way to call workflows).
- Drag-and-drop drawing on a canvas: the step cards and the live diagram cover the same ground.
