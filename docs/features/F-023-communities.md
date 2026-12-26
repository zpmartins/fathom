# F-023: Communities (communities of practice, guilds, recurring forums)

| | |
|---|---|
| **Status** | Done |
| **Phase** | 2 |
| **Depends on** | F-001, F-004, F-006 (the status-page engine), F-003 (meetings), F-020, F-021 |

## Summary
A third kind of page next to initiatives and platforms, for the gatherings that come back on a subject and cut across both: communities of practice, guilds, chapters, cross-team forums. Each has a page with its purpose, cadence, host and members, its meetings, the tasks it owns and the files it received. The web UI calls them **Groups** (plain), **Communities** (formal) or **Guilds** (nautical).

## Why
Apart from the initiatives and platforms, the owner attends regular meetings on a subject (an architecture community of practice, a reliability forum, a transversal team meeting). Their decisions, follow-ups and people were scattered across meeting pages with nothing to collect them, and they have no green, amber or red status to fit an initiative or platform page.

## User stories
- As the owner, I open a community and see why it exists, how often it meets, who hosts it and who takes part, when it last met, its meetings, its open tasks and its files.
- As the owner, I tag a meeting with its community and it shows on the community's page; its date becomes "last met".
- As the owner, I type "write the ADR primer with @Bob in the guild Architecture by friday" and the to-do is tagged with the guild.
- As the owner, I write "talked ADRs with Lena in the guild Architecture" in the worklog and the line links the guild, so the guild's page shows it.
- As the owner, before a calendar event called "Architecture guild" the prep shows the guild's purpose, last meeting and open to-dos.
- As the owner, I see on a person's page the communities they belong to.

## Behaviour
- **Pages.** `wiki/communities/<slug>.md`, `type: community`, maintained by the `communities` agent with the `community-page` skill. Fields: `purpose` and `cadence` (required), `format` (free text: community of practice, guild, forum), `host`, `members` (`[[person]]` or `{person, role}`), `topics`, `channels`, `aliases`, `phase: planned | active | closed` (default active). There is no status: `status_check` checks the purpose, cadence, people, phase and sections instead.
- **Sections:** Purpose, Members (generated), Recent decisions, Next steps, Open actions (generated), Meetings (generated), Network diagram (generated). A `files` block is added once files are kept with it.
- **Built on the status-page engine** ([ADR-0011](../decisions/0011-typed-status-pages.md)): `COMMUNITY` is a third `PageKind` with `has_status=False`. The `members` block lists the kind, cadence and last meeting date, the host first (role "host"; a host also listed under members keeps both roles, "host, Sponsor") then the members with roles, the topics and the channels. `community-actions` lists the open tasks tagged `#community/<slug>`. `meetings` lists the meetings whose `communities` field names it.
- **Tasks.** `#community/<slug>` on a task line. `wiki/actions.md` gets a "By community" section for tasks with no initiative or platform tag; the last section is now "No initiative, platform or community". `filter_actions`, the `list_actions` tool, the MCP `list_actions` and `fathom actions --community` filter by it.
- **People.** The `involvement` block and `dashboard_data` list each person's non-closed communities with their role; open tasks with only a community tag count under it.
- **Portfolio.** `wiki/overview.md` gets a third table, `portfolio-communities` (Community, Cadence, Host, Members, Open actions, Last met). In an existing overview it goes right after the platforms table.
- **Graph.** Community nodes; `host` and `members` become `member` edges with the role; `communities` on any page is a relation field.
- **Search.** Chunks carry the communities a page names (`communities`, or the page itself). `search_wiki`, the MCP `search_knowledge` and `fathom search` take `community`. The index schema is now 3: the first sync after the upgrade rebuilds the index from the stored vectors, so nothing is embedded again.
- **Worklog** ([F-021](F-021-worklog.md)). Community pages are a fourth kind of name. The cue words "guild", "community", "group", "forum", "chapter" and "cop" (and their plurals) before a name say it means a community. Entries are filtered with `community`.
- **Quick capture.** A to-do that names an initiative, platform or community page right after a word that says its kind ("in the guild Architecture", "for the project billing") is tagged `#<kind>/<stem>`. A name with no such word gives no tag.
- **Received files** ([F-020](F-020-received-files.md)). A file can be kept with communities (`communities` on the source page; `attach_file`, `fathom attach --community`, the Files card on the community's dashboard).
- **Meeting prep.** When an event's title holds a community's title, page name or alias as whole words (the longest match wins), the prep starts with the community: purpose, cadence, last meeting and its open to-dos.
- **Working notes** go on community pages too.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom communities [--all]`, `fathom community <name>`, `--community` on `actions`, `search`, `worklog`, `attach`, `files`; `fathom graph --focus <community>` |
| Web UI | Dashboard: a Groups / Communities / Guilds card on the overview and a view per community (members, last met, meetings, open tasks, files, worklog); People shows a person's communities; the Graph colours community nodes; To-dos show community tags; the Worklog filters by community; Today's prep shows the community of a meeting |
| MCP | `community_status` (read), the `fathom://communities/{slug}` resource, `community` on `search_knowledge` and `list_actions` |
| Agents | `communities` agent and `community-page` skill; the orchestrator routes community requests there; the meetings, actions, librarian and inbox-calendar agents tag and link communities |

## What it touches
- **Vault:** `wiki/communities/`, the `communities` field on meetings, sources and other pages, `#community/<slug>` tags, the `members`, `community-actions`, `meetings`, `files` and `graph` blocks on community pages, `portfolio-communities` in `wiki/overview.md`, the `involvement` block on people pages.
- **Code:** `core/status_pages.py` (`COMMUNITY`), `core/actions.py`, `core/graph.py`, `core/worklog.py`, `core/quick_capture.py`, `core/attachments.py`, `core/prep.py`, `core/search/*`, `core/mcp_server.py`, `core/tools.py`, `cli/app.py`, `web/screens/Dashboard.tsx`, `web/naming.ts`.

## Acceptance criteria
- [x] A community page lists its members, open actions and meetings, and has no status. (`test_community_page_gets_members_actions_and_meetings`, `test_community_has_no_status_but_its_own_checks`)
- [x] The overview, people pages and `dashboard_data` cover communities. (`test_overview_people_and_dashboard_data`)
- [x] The graph, search and the MCP server know communities. (`test_graph_links_members_and_meetings`, `test_search_knows_a_pages_communities`, `test_mcp_community_status`)
- [x] A worklog line and a quick-capture to-do link or tag a community named after its kind word. (`test_worklog_links_a_guild_named_after_its_word`, `test_quick_capture_tags_a_todo_for_its_guild`)
- [x] A file can be kept with a community; prep names the community of an event. (`test_a_file_can_be_kept_with_a_community`, `test_prep_names_the_community_of_a_calendar_event`)
- [x] The CLI and web API list communities. (`test_cli_lists_and_shows_communities`, `test_web_dashboard_and_worklog_filter`)

## Known limits
- No progress history for communities: they own tasks but have no done/total target, so the dashboard shows open and overdue tasks, not a burn-up.
- A meeting is linked to its community by the `communities` field. The meetings agent adds it when the meeting clearly belongs to one; meetings captured before have to be tagged by hand or by asking the `communities` agent.
- Homes made before this change do not allow the MCP `community_status` tool yet: add it to the `fathom-mcp` read rule in `approvals.yaml` (new homes have it).
