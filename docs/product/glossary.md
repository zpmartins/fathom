# Glossary

| Term | Meaning |
|---|---|
| **Vault** | The folder, under git, that holds everything: `raw/`, `wiki/`, `AGENTS.md`, generated graph files and the rebuildable search index. See [vault format](../architecture/vault-format.md). |
| **Raw source** | An immutable input such as a meeting capture, transcript, email, document or corporate query result. It is stored under `raw/`. Agents read it and never edit it. |
| **Wiki page** | A markdown page under `wiki/`, written and maintained by agents. Each page has frontmatter and `[[links]]`. |
| **Schema** | `AGENTS.md`: the vault's conventions and workflows. It is loaded as memory by every agent. |
| **Ingest** | Processing a new raw source: summarise it, then update every wiki page it touches, the index and the log. |
| **Query** | Answering a question from the wiki, with citations. Good answers are saved back to the wiki as analysis pages. |
| **Lint** | A health check of the wiki that looks for contradictions, stale claims, orphan pages, missing links and duplicates. |
| **Compile** | The final step after a source is understood: write and update pages, actions, links, the search index and the graph, then commit. |
| **Orchestrator** | The main agent. It talks to the user and delegates work to specialised agents. |
| **Agent** (specialised) | A subagent defined by a folder under `agents/`, with its own prompt, tools, model and skills. See [agent contract](../architecture/agent-contract.md). |
| **Skill** | A reusable instruction pack (a `SKILL.md` folder) that agents load when they need it, for example *ingest*, *lint* or *page conventions*. |
| **Routine** | A named, schedulable task, e.g. `inbox`, `daily-brief` or `weekly-review`. It is a prompt file, `routines/<name>.md`; `fathom run <name>` runs it, and `fathom serve` runs it on the schedule in `config.yaml`. |
| **Owner answer** | The owner's own words: an answer to an `ask_user` question, or a comment on an approval. Fathom records each one by code with an id (`A-3f2a`) in `state.sqlite`. Only an owner answer can become a note. |
| **Note** (working note) | A lasting rule the owner taught Fathom, written as `- 📌 <text> · <date> · from [[<source>]] · answer A-<id> ^n-<id>` on a subject page. The owner confirms each one before it is saved. |
| **Working notes** | The `## Working notes` section of a person, org, platform or initiative page, holding its notes and the owner's own sentences. Owner text: Fathom only adds or removes a note there after the owner confirms. Agents read it before handling anything about that page. See [vault format](../architecture/vault-format.md#working-notes). |
| **Worklog** | What the owner worked on, by day: lines they write (names linked to people, platforms and initiatives, kept on `wiki/worklog/<date>.md`) and what they did in Fathom, read back from commits, chat turns and approval answers. See [F-021](../features/F-021-worklog.md). |
| **Attention page** | `wiki/attention.md`: questions and approvals waiting, emails not placed, notes learned and tasks due, rebuilt after every session. `fathom chat` offers to go through it when it starts. |
| **Capture** | The timestamped comments (`- [HH:MM:SS] <text>`) the user types during a meeting, saved as `raw/meetings/*.capture.md`. No LLM runs while typing. Ending the meeting seals it: the file becomes read-only. |
| **Clarify loop** | After a meeting, the agent keeps asking the user questions (at most 3 at a time) until `meeting_gaps` reports nothing missing, or the owner says *skip* or *unknown*. It can be paused and resumed with `fathom meeting review`. |
| **Generated block** | A part of a page between `<!-- name:start -->` and `<!-- name:end -->` that Fathom rebuilds (`graph`, `actions`, `meetings`, `scope`, `profile`, `initiatives`, `involvement`, `members`, `community-actions`, `portfolio-initiatives`, `portfolio-platforms`, `portfolio-communities`, `attention`). Text outside the markers is never touched. |
| **Initiative** | A piece of work with a goal, objectives and an end, such as a rollout or a migration. It lives in `wiki/initiatives/<slug>.md` and spans one or more platforms. |
| **Platform** | A system or product that the owner's teams run, such as Billing or CRM. It lives in `wiki/platforms/<slug>.md`, with a team, technologies, repositories and the initiatives that touch it. |
| **Community** | A regular gathering on a subject that cuts across initiatives and platforms, such as a community of practice, a guild, a chapter or a cross-team forum. It lives in `wiki/communities/<slug>.md` with its purpose, cadence, host and members, and collects its meetings, its `#community/<slug>` tasks and its files. It has no status. The web UI calls it a group (plain), a community (formal) or a guild (nautical). |
| **Guild** | The nautical name for a community. |
| **Scope** | The platforms an initiative touches, each with a state, its tasks, topics and contacts. It is shown in the initiative's generated `scope` block. |
| **Involvement** | Where a person takes part: platforms they are on the team of, initiatives where they are a contact, communities they host or belong to, and their open tasks. It is shown in the `involvement` block on their page. |
| **Portfolio** | The three tables in `wiki/overview.md`: initiatives and platforms with status, trend and top risk, and communities with cadence, host, members and when each last met. |
| **Action item** | A task line (`- [ ] … 👤 … 📅 …`) that lives in the page where it came from. `actions.md` is a generated, consolidated view of all of them. |
| **System** | A registered corporate system, either `api`, `web` (browsed through Chrome DevTools) or `mcp`. It is described in `wiki/systems/<name>.md`, with its limits, and is the source `system:<name>` in the approval policy. |
| **Limit gate** | The check that applies a system's limits (hosts, paths, methods, page and request budgets, explore mode) to each call. It can only make a decision stricter. |
| **Approval policy** | `approvals.yaml`: the user's rules deciding whether each tool call is `allow`, `ask` or `deny`. See [approval policy](../architecture/approval-policy.md). |
| **Model profile** | A named LLM or embedding configuration (provider, model, endpoint) chosen per agent. |
| **MCP** | Model Context Protocol. Fathom *uses* MCP servers (mail, calendar, Chrome DevTools…) and also *is* one (see [F-012](../features/F-012-mcp-server.md)). |
| **Import** | Bringing in an existing notes archive (Obsidian, Notion, Markdown): copied as it is into `raw/imports/<name>/` in one commit, then ingested one note per conversation. Imported again, it is merged, duplicated or replaced, as you choose. See [F-017](../features/F-017-notes-import.md). |
| **Digest** | The weekly "what changed" page: tasks done and due, status changes, meetings and pages, read from the vault's history with no model call. Saved as `wiki/digests/<date>.md`. See [F-018](../features/F-018-weekly-digest.md). |
| **Budget** | The monthly cap on model spend (`budget.monthly_usd`); once reached, model calls are refused until the next month. See [configuration](../architecture/configuration.md#usage-and-the-monthly-budget). |
| **Token limit, model cap** | What one request, one agent or one model may use before Fathom pauses and asks you. A request is one message to Fathom with everything it sets off. See [F-052](../features/F-052-token-limits.md). |
| **Naming style** | What the web UI calls things: plain (goals, projects, groups, to-dos), formal (initiatives, platforms, communities), nautical (expeditions, ships, guilds, duties), Galaxy (missions, starships, enclaves, orders), Epic quest (quests, realms, fellowships, errands) or Pirates (voyages, galleons, coves, bounties). Labels only; the vault's names never change. You can add your own ([F-050](../features/F-050-own-naming-styles.md)). |
| **ADR** | Architecture Decision Record: a short document explaining one significant decision. |
