# F-048: Two-way issue to-dos

| | |
|---|---|
| **Status** | Shipped (live check open) |
| **Phase** | 4 (real use) |
| **Depends on** | F-004 (to-dos), F-013 (MCP servers), F-019 (connections), F-034 (dummy mode) |
| **Decisions** | [ADR-0018](../decisions/0018-platform-independent-connections.md) |

## Summary
A to-do that names an issue in your tracker is linked to it, both ways. Write `issue ABC-123` in a capture (it is kept as `🎫 ABC-123`). When the issue is done in the tracker, Fathom ticks the to-do. When you tick the to-do first, Fathom asks in **Waiting for you** whether to move the issue to done; **Move to done** does it, **Not now** leaves it. It works with any issue tracker that has an MCP server. Settings → Integrations → **Issue to-dos**, off by default.

## Why
The owner tracks their own work as Fathom to-dos and the team's work in an issue tracker. The same item in both places drifts: done in one, open in the other, and the daily brief nags about work that is finished.

## User stories
- As the owner, I capture `Review the export PR issue ABC-123 by friday` and it disappears from my list once the issue is closed.
- As the owner, I tick a linked to-do and get one tap to close the issue too, without opening the tracker.
- As the owner, I am never surprised by a change in the tracker I did not ask for.

## Behaviour

```mermaid
flowchart LR
  subgraph Tracker["Your issue tracker (any MCP server)"]
    i["ABC-123"]
  end
  subgraph Fathom
    t["- [ ] Review the export PR 🎫 ABC-123"]
    w["Waiting for you<br/>Move ABC-123 to done?"]
  end
  i -- "done in the tracker<br/>(check every 30 min)" --> t
  t -- "you tick it here" --> w
  w -- "Move to done" --> i
```

1. **Linking.** A to-do whose text holds `🎫 KEY` is linked to that issue. Quick capture (the Capture box, `fathom capture`, mail capture) turns `issue KEY` or `ticket KEY` (a colon is fine) into `🎫 KEY`. A key can be `ABC-123`, `INC0012345`, `#123` or `team/repo#123`. It stays in the to-do's text, so it works in any editor and in Obsidian.
2. **Tracker to Fathom.** Each check (`issue_todos.schedule`, every 30 minutes, or **Check now**, or `fathom issue-todos`) reads the status of each open linked to-do's issue (up to 50 a check). An issue whose status, or status group, is one of the connection's `done` words ticks the to-do in one commit; a repeating to-do adds its next one as when you tick it.
3. **Fathom to the tracker.** A linked to-do that is ticked while its issue is not done is offered once in **Waiting for you → Issues to move** (and counted on the bell). **Move to done** makes the first move that leads to a done status; if there is none you can make, it says so and keeps waiting. In a tracker with no named moves, it calls the tool that sets the status. **Not now** drops the offer for that to-do for good.
4. **Only the status is read.** No issue text enters the vault, a commit (beyond the status name) or a model, so the outside-content guard has nothing to mark.
5. **Any tracker** ([ADR-0018](../decisions/0018-platform-independent-connections.md)): the **Issue tracker** connection (`issue_todos.source`) names the MCP server, the tool that reads an issue, the optional tool that lists its moves, and the tool that moves it. A tool set to Block in Settings → MCP servers is not called; your press of **Move to done** is the approval for the write.
6. **Dummy mode**: a dummy tracker, `<home>/dummy-issues.json`; `fathom issue-todos dummy ABC-1 --status Done --done` sets an issue.

## Interfaces
| Interface | What the user does |
|---|---|
| Capture | `… issue ABC-123 …` in a to-do |
| Web UI | Settings → Integrations → **Connections → Issue tracker** (server and tools) and **Issue to-dos** (switch, Check now, results); Waiting for you → **Issues to move** (Move to done, Not now) |
| CLI | `fathom issue-todos [--dry-run]`, `fathom issue-todos offers [--move ID \| --dismiss ID]`, `fathom issue-todos dummy KEY [--status S] [--done]` |
| API | `GET/PUT /api/settings/issue-todos`, `POST /api/issue-todos/check`, `GET /api/issue-todos/offers`, `POST /api/issue-todos/offers/{id}` |
| Config | `issue_todos: {enabled, schedule, source}` ([configuration](../architecture/configuration.md#issue-to-dos)) |

## What it touches
- **Code:** `core/issue_todos.py`; `core/connections.py` (the `issues` job), `core/quick_capture.py` (`issue KEY` → `🎫 KEY`), `core/scheduler.py` (job `fathom:issue-todos`), `core/config.py` (`IssueTodosCfg`).
- **Vault:** the `🎫 KEY` marker in a to-do's text ([vault format](../architecture/vault-format.md)); ticks are ordinary commits.
- **Home:** `issue-todos.json` (0600): last check, results, offers, answered to-dos.

## Acceptance criteria
- [x] A done issue ticks its to-do in one commit; a ticked to-do with an open issue is offered once (`tests/test_issue_todos.py`).
- [x] Move to done makes the move into done, or sets the status in a tracker with no named moves; Not now is for good; dry run changes nothing.
- [x] The connection's tools get the issue key and their own fixed arguments; a blocked tool is not called.
- [x] Quick capture links `issue KEY` and `ticket KEY`.
- [x] The settings card and the offers in Waiting for you (`issuetodos.test.tsx`).
- [ ] Checked live against the owner's tracker (no live tests yet).

## Known limits
- The tracker's MCP server must reply in JSON.
- A to-do reopened in Fathom does not reopen the issue, and an issue reopened in the tracker does not reopen the to-do.
- **Upgrading from 0.1.0:** the feature had another name and settings; the first `fathom` command converts them, and to-dos already linked keep working ([F-019](F-019-integration-plugins.md#upgrading-from-010)).
