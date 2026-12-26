# F-006: Initiatives and platforms

| | |
|---|---|
| **Status** | In progress |
| **Phase** | 1 |
| **Depends on** | F-001, F-004; F-005 (people), F-009 (for diagrams) |

## Summary
One consolidated status page for each initiative and each platform, with two portfolio tables across all of them, and a view of where each person is involved. The same data feeds the terminal tables now and the web dashboard later.

## Why
The owner works on several initiatives across several platforms, and people take part in many of them. Each page's status needs to be pulled together from meetings, tasks, email and systems, instead of being rebuilt in their head every time.

## User stories
- As the owner, I open an initiative and see its status, goal, objectives, the platforms it touches (each with a state and its tasks, done ones included), recent decisions, next steps, risks, and linked meetings.
- As the owner, I open a platform and see its status, team and roles, technologies, repositories, connected platforms, the initiatives touching it, and its open actions.
- As the owner, I open a person and see which platforms and initiatives they are involved in, and their open tasks.
- As the owner, I see two portfolio tables, one for initiatives and one for platforms, on one page.
- As the owner, I get a weekly review that asks me to confirm or correct each status (plan 1C).

## Behaviour
- The `initiatives` agent maintains `wiki/initiatives/<slug>.md`. The `platforms` agent maintains `wiki/platforms/<slug>.md`. Both are built on one status engine: a status, its citation check, the generated blocks, the portfolio row and the CLI table are written once for the two kinds ([ADR-0011](../decisions/0011-typed-status-pages.md)).
- **Initiative sections:** Status, Goal, Objectives (prose), Scope (generated), People, Recent decisions, Next steps, Risks and issues, Meetings (generated), Network diagram (generated).
- **Platform sections:** Status, Goal, Profile (generated), Initiatives (generated), Recent decisions, Next steps, Risks and issues, Open actions (generated), Meetings (generated), Network diagram (generated).
- **Scope.** An initiative lists its platforms in frontmatter, each with optional contacts, topics and a state. The `scope` block shows a table (`Platform | State | Tasks | Topics | Contacts`) and a task list per platform. Tasks are matched by the tags `#initiative/<slug>` and `#platform/<slug>`.
- **State per platform** is derived from the tasks: none done is "not started", some done is "in progress", all done is "closed". An explicit `state` in frontmatter wins, and is shown with " (set)". Open tasks stay listed even when the state is set to closed. Done tasks stay visible.
- **People.** A generated `involvement` block on each person's page lists their platforms (with role), the initiatives where they are a contact, and their open tasks. A person with no involvement gets no section.
- **Portfolio.** `wiki/overview.md` holds two tables, `portfolio-initiatives` and `portfolio-platforms`. Closed initiatives are left out of the first.
- **Status** is proposed by the agent from evidence, with sources cited. A status without a citation is flagged by `status_check`.
- **Communities.** A third kind on the same engine, with no status, covers the regular gatherings that cut across initiatives and platforms (communities of practice, guilds, forums): see [F-023](F-023-communities.md). The overview then holds a third table, `portfolio-communities`.
- **Files.** Files received about an initiative or platform are listed in a generated `files` block under `## Files` ([F-020](F-020-received-files.md)).
- **`dashboard_data`** returns the initiatives, platforms and people as plain data, each with its page path (and each initiative's milestones). The terminal tables and the web dashboards use it.
- **Progress over time** (`core/progress.py`, `progress_history`) is read back from the vault's git history: for the last commit of each day, `git grep` finds the task lines and the `status:` lines, and done/total is tallied per initiative and per platform with the same tags as the scope table. Today's point is the working tree. Nothing extra is stored. A renamed tag or page drops out of the history under its old name.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom initiatives [--all]`, `fathom initiative <slug>`, `fathom platforms`, `fathom platform <slug>` |
| Web UI | Progress dashboards (all initiatives, one initiative, one platform), fed by `dashboard_data` and `progress_history` via `GET /api/dashboard?days=` ([F-011](F-011-web-ui.md)) |
| MCP | `initiative_status`, `platform_status` (read, [F-012](F-012-mcp-server.md)) |

## What it touches
- **Vault:** `wiki/initiatives/`, `wiki/platforms/`, `wiki/overview.md`, and the `involvement` block on `wiki/people/`. See the [vault format](../architecture/vault-format.md) for the frontmatter and block formats.
- **Agents:** `initiatives`, `platforms`. Tool: `status_check`. Routine: `weekly-review` (built in, off until you schedule it).

## Acceptance criteria
- [x] The state of each platform in an initiative is derived from tasks, and an explicit state overrides it. (`test_f006_platform_state_is_derived_with_an_override`)
- [x] Done tasks stay visible in the scope. (`test_f006_done_tasks_stay_visible_in_the_scope`)
- [x] A platform page shows its profile, and the initiatives touching the platform. (`test_f006_platform_shows_profile_and_initiatives`)
- [x] A person's page shows their involvement. (`test_f006_people_involvement`)
- [x] `wiki/overview.md` has one table for initiatives and one for platforms. (`test_f006_two_portfolio_tables`)
- [x] A status change without a citation is flagged. (`test_f006_status_without_a_citation_is_flagged`)
- [x] `dashboard_data` covers initiatives, platforms and people. (`test_f006_dashboard_data_covers_initiatives_platforms_and_people`)
- [x] After a meeting tagged with an initiative or platform, that page lists the meeting and its decisions and actions. (Decisions since [F-046](F-046-decision-log.md); before it, partly met: the meeting and open actions are listed automatically; decisions are agent prose with no automatic check. `test_f006_tagged_meeting_is_listed_on_initiative_and_platform_pages` proves the meeting and the actions only.)

## Known limits
- Built: the weekly review (the `weekly-review` routine, where the owner confirms or corrects each status, per initiative and platform; run it with `fathom run weekly-review` or schedule it), the web Progress dashboards, the MCP read tools, and the weekly "what changed" digest ([F-018](F-018-weekly-digest.md)), which lists status changes. The real-model weekly review has not been run (no live tests).
- **Decisions:** met by the decision log ([F-046](F-046-decision-log.md)): each page has a generated `## Decision log` with every decision from the meetings that name it.
- A task tagged with a platform that the initiative does not list still gets a row, and `status_check` reports the mismatch. A tag slug with no page is reported too.
- An initiative and a platform with the same page stem are reported by `status_check`. Stems must be unique across the wiki.
- Malformed generated-block markers are skipped and warned about on every turn until they are fixed. Text outside the blocks is never changed.
- The follow-up task format that the 1C inbox agent will use is fixed now: `- [ ] <text> 👤 [[<owner>]] 📅 YYYY-MM-DD #initiative/<slug> #platform/<slug> ^a-<id>`.
