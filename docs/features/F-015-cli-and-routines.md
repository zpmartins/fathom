# F-015: CLI and routines

| | |
|---|---|
| **Status** | Shipped (the Docker live check is open) |
| **Phase** | 1 |
| **Depends on** | F-002 |

## Summary
The `fathom` command-line tool, plus **routines**: named tasks that can be scheduled, like a daily brief or a weekly review.

## Behaviour
- **CLI** (Typer + Rich): `init`, `chat`, `ingest`, `ask`, `search`, `lint`, `graph`, `reindex`, `meeting …`, `actions …`, `initiatives`, `initiative`, `platforms`, `platform`, `communities`, `community`, `people`, `prep`, `systems …`, `agents …` (`list`, `new`, `templates`, `drafts`, `import`, `export`, `copy`, `test`), `approvals …`, `config …`, `secret set`, `mcp-servers test`, `routines list`, `run <routine>`, `serve`, `notify test`, `usage`, `backup run`, `backup status`, `import notes|status|continue`, `digest`, `mcp` (Phase 2), `doctor` and `first-run` ([F-033](F-033-setup-check.md)).
- **Routines:** each is a prompt file in `routines/<name>.md`, run by the orchestrator on the thread `routine-<name>-<date>`. A file in the Fathom home's `routines/` adds a routine or replaces a built-in one. Built-in routines:
  - `inbox`: new email, one thread per email (see [F-007](F-007-email-calendar.md)); prints `Inbox: <n> handled, <m> waiting for you, <k> failed.`
  - `daily-brief`: today's calendar, due actions and the attention page
  - `weekly-review`: confirming initiative and platform statuses, plus lint
- **Scheduling:** while `fathom serve` is running, an in-process scheduler (APScheduler) runs routines on the schedules set in `config.yaml`, one at a time, and logs each run to `routines.log` in the Fathom home. A failing routine does not stop the others. A routine still waiting for the owner is not started again; the inbox always runs, because only its waiting emails wait. cron or launchd running `fathom run <name> --no-input` works too. `docker compose up -d` runs `fathom serve` (see [ADR-0012](../decisions/0012-docker-deployment.md)).
- **Approvals during routines:** a routine that reaches an `ask`, a question or a note to confirm pauses. In a terminal, `fathom run` asks at once; with `--no-input` (or no terminal) it prints that the routine is waiting. The pending item appears next time in `fathom chat` (or the web UI in Phase 2), and the routine resumes from the same point after the decision.
- **Notices:** with a `notify:` section in `config.yaml`, a scheduled run that ends `waiting` or `error` (configurable) POSTs a one-line notice, such as an [ntfy](https://ntfy.sh) push to your phone (or JSON for Slack and Gotify). It names the routine and outcome only, with secret values masked; each wait or failure is announced once per thread (`notify-state.json`), and a notice that was not delivered is tried again on the next run; a failed notice never stops the routine. `fathom notify test` checks the setup. See [configuration](../architecture/configuration.md#notifications).
- **Backup:** with `backup.remote` set, `fathom serve` also runs a `vault backup` job on `backup.schedule` (default `0 3 * * *`): it commits the owner's edits and pushes to the remote, never forcing. A failure is logged in `backup.log` and sends a notice. See [configuration](../architecture/configuration.md#vault-backup).
- **Stopping `fathom serve`:** Ctrl+C (or SIGTERM) starts nothing new and lets running work finish, so its edits are committed. If that takes more than a moment, the terminal says what it is waiting for (a chat reply and the tool it is using, a scheduled job by name, a workflow run, an MCP client's agent run ...), again when that changes, after 10 seconds, and then every 30 seconds. **A second Ctrl+C quits at once**: the unfinished work is lost, and pages it had already changed stay changed in the vault, to be committed with your own edits at the next turn. Connected MCP clients that are only listening are disconnected and never hold up a stop.
- **Adding a routine** means adding a file. No code change.

### The flow in one picture

```mermaid
sequenceDiagram
  participant Cfg as config.yaml
  participant S as fathom serve (APScheduler)
  participant R as run(name)
  participant Sess as FathomSession
  participant Log as routines.log
  Cfg->>S: one cron job per enabled routine with a schedule
  S->>R: the job fires (one at a time, misfires coalesced)
  alt not the inbox and a routine-name-* thread is waiting
    R->>Log: waiting (not started again)
  else
    R->>Sess: run the routine (inbox: run_inbox)
    Sess-->>R: done / waiting / error
    R->>Log: at, routine, outcome, thread, commit
  end
  opt outcome in notify.when, not yet announced for this thread
    R-->>R: POST a one-line notice to notify.url
  end
  Note over S: SIGTERM or Ctrl-C: stop scheduling,<br/>say what is unfinished, wait for it to commit<br/>(a second Ctrl-C quits at once)
```

## Acceptance criteria
Tests: `tests/test_acceptance_phase1c.py` (`test_f015_*`).

- [x] `fathom run daily-brief` works with no server running.
- [x] A routine paused for approval resumes from the same point after approval.
- [x] A new `routines/foo.md` is runnable as `fathom run foo`.
- [x] `fathom run inbox --no-input` prints the summary line.
- [ ] `fathom serve` in Docker (`docker compose build` and `up`): owner live check.
- [x] The web UI's routine views (Settings → Schedules, History) and pending items (Waiting for you), and `fathom mcp` ([F-011](F-011-web-ui.md), [F-012](F-012-mcp-server.md)).
