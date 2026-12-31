# F-043: Agent workflows as a graph

| | |
|---|---|
| **Status** | Shipped (live check open) |
| **Phase** | 5 (bigger bets) |
| **Depends on** | F-045 (agent dry run), F-044 (outside-content guard), F-013 (approval policy), F-022 (easy agents) |
| **Decisions** | None |

## Summary
The owner draws a **workflow**, or describes it in words and lets a chat build it: a chain of steps where one agent's reply feeds the next. A step is one of four kinds:

- an **agent step** sends a prompt to one of Fathom's agents (or to Fathom itself);
- a **remote agent step** sends a message to a trusted agent elsewhere over A2A ([F-042](F-042-remote-agents-a2a.md)), asking you first unless that agent is set to Run;
- an **approval stop** ("your check", "hold point") waits until the owner says **Go on** or **Stop here**;
- a **branch** picks the next step from words in the reply of the step before it.

Workflows run locally on LangGraph, the graph library Fathom's agents already use. Settings → **Workflows** draws and runs them; `fathom workflow` does the same in a terminal. Every save is kept as a **version**, and a workflow can run on one or more **schedules**.

## Why
Some work is always the same chain: read a meeting's notes, draft a status update, let the owner read it, file it. Doing it in chat means typing the same three requests and copying replies between them. A workflow keeps the chain, keeps the owner's check in the middle, and every step still follows the owner's tool settings.

## User stories
- As the owner, I draw "status update" once: gather the notes, draft, my check, file. On Friday I type the meeting's name and press Run.
- As the owner, when the notes say a project is blocked, the workflow writes me a note about it and doesn't draft a cheerful update.
- As the owner, I describe a workflow in a sentence, look at what the chat proposes, and decide whether it replaces what I had.
- As the owner, I see how a workflow changed over time, and go back to an earlier version.
- As the owner, I have the status update start by itself every Friday, and find it waiting at my check.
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

### Building it by chat

**Describe it**, at the top of the same page, builds or changes the workflow from a description. Each message is one call to the default model (it costs tokens and counts in Usage, outside any agent). It has no tools and reads nothing from the vault: it sees the conversation, the definition on the page, the names and descriptions of your agents, and the workflow's schedules.

![The chat proposes a workflow and asks before it replaces the definition](../guide/images/workflows/4-chat-light.png)

- The answer shows what would change, the new diagram, and **Replace the current definition?** with **Replace it** and **Keep mine**. **Undo** puts the earlier definition back, as long as you have not edited the new one.
- Nothing is saved until you press **Save**.
- A follow-up ("make my check come first") works on what is on the page and remembers the conversation. The conversation is gone when you leave the page.
- The model may ask a question back when it can't make a sensible workflow yet.
- Its definition goes through the same check as a drawn one, and must name agents you have. One that fails goes back to the model once with the reason; if it fails again, the page says why and offers nothing to replace.
- "Every Friday at 16:00" in the description suggests a schedule, which is added when you save. You can leave it out.
- In dummy mode it answers with the example workflow and calls no model.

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

## Versions

Each save that changes something keeps the whole workflow as a numbered version. **Versions** on a workflow's card lists them, newest first: when, where it came from (saved on the page, built by chat, edited in the file, saved in a terminal, restored) and what changed, in words. **Open** shows the difference line by line and the diagram. **Restore** saves an earlier version again as the newest one, so no version is ever lost.

![A workflow's versions, with the difference of one](../guide/images/workflows/5-versions-light.png)

A file edited by hand becomes a version when Fathom next reads it: when it is listed, run or saved over. Each run says which version it ran. Deleting a workflow keeps its versions: `fathom workflow restore <name> <version>` brings it back.

## Schedules

**Add a schedule** on a workflow's card runs it by itself: when (a cron time, with common ones to pick) and the input each run starts with. A workflow can have several, for example one for each project. The switch turns one off without removing it. Settings → Schedules lists them too.

![A workflow with a schedule](../guide/images/workflows/6-schedule-light.png)

- They run while `fathom serve` runs, one at a time with the routines, in the computer's local time.
- A scheduled run is the same as pressing **Run**: tools follow your settings, and it stops at your check and shows in **Waiting for you**.
- While a schedule's last run still waits for you, that schedule starts no new one.
- When `notify:` is set, a run that waits or fails sends the same notice as a routine, once.
- A workflow that can't run (a missing agent, say) says so on its schedule and in `fathom doctor`.
- Deleting a workflow removes its schedules.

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
fathom workflow versions status-update [2]      # what changed in each version, or one of them
fathom workflow restore status-update 1         # save version 1 again as the newest
fathom workflow schedule status-update "0 16 * * 5" --input "the Kelp weekly sync"
fathom workflow schedules
fathom workflow unschedule <schedule>
```

A running `fathom serve` takes up a schedule changed in the terminal when it restarts; one changed on the page applies at once.

## Where things are

| What | Where |
|---|---|
| Workflows | `<home>/workflows/<name>.yaml`: settings, so agents can't read or change them (ADR-0016) |
| Runs | `<home>/workflows.sqlite` (0600): one row per run with its workflow, and the LangGraph checkpoints |
| Versions | `<home>/workflows.sqlite`, table `versions` |
| Schedules | `workflow_schedules:` in `config.yaml` ([configuration](../architecture/configuration.md#workflows)) |
| Step conversations | `state.sqlite`, threads `workflow-<name>-<time>-<id>-<step>` |
| Code | `core/workflows.py`, `core/workflow_versions.py`, `core/workflow_schedules.py`, `core/workflow_assist.py`, `web/workflows_api.py`, `cli/workflow.py`, `web/src/screens/settings/Workflow*.tsx` |
| API | `GET /api/workflow-runs/waiting` (runs at an approval stop), `GET /api/workflows`, `POST /api/workflows/preview`, `PUT`/`DELETE /api/workflows/{name}`, `POST /api/workflows/{name}/run`, `GET`/`POST /api/workflow-runs/{run}`, `POST /api/workflows/assist` (the chat), `GET /api/workflows/{name}/versions[/{n}]`, `POST /api/workflows/{name}/versions/{n}/restore`, `POST /api/workflows/{name}/schedules`, `GET /api/workflow-schedules`, `PUT`/`DELETE /api/workflow-schedules/{id}` |

## Acceptance criteria
- [x] A workflow of agent steps, approval stops and branches is checked (names, links forward only, known `{{step}}`s) and drawn as a diagram.
- [x] A run sends each agent step as a turn, passes replies on, and stops at approval stops until Go on or Stop here.
- [x] A tool that asks pauses the run; after it is answered, Continue goes on without sending the step again.
- [x] A step after one that read outside content is marked as having read it.
- [x] A dry run goes through every step with nothing written or sent and keeps no record.
- [x] A failed step can be tried again; a waiting run is not changed by editing the file.
- [x] Settings → Workflows draws, saves, runs and continues workflows; `fathom workflow` does the same.
- [x] A description in the chat gives a checked definition; it replaces the one on the page only after **Replace it**, and nothing is saved before **Save**.
- [x] Every save that changes something is a version with what changed in words; any version can be restored; a file edited by hand is kept before it is saved over.
- [x] A schedule runs a workflow with its input, stops at approval stops, starts no second run while one waits, and sends a notice once.
- [ ] Owner live check: describe a workflow to a real model in the chat, use its answer and save it.
- [ ] Owner live check: run the example workflow against a real model on the demo vault.

## Not included
- Steps that run at the same time (parallel branches) and loops.
- A run at one single time: schedules repeat.
- Drag-and-drop drawing on a canvas: the step cards and the live diagram cover the same ground.
