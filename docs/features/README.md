# Feature specs

There is one file per feature, named `F-<number>-<slug>.md`. The status and phase of every feature are tracked in the [roadmap](../product/roadmap.md). To add a new one, copy [`_template.md`](_template.md) and follow [adding a feature](../process/adding-a-feature.md).

| ID | Feature |
|---|---|
| [F-001](F-001-knowledge-wiki.md) | Knowledge wiki (ingest, query, lint) |
| [F-002](F-002-agent-platform.md) | Agent platform and extensibility |
| [F-003](F-003-live-meeting-capture.md) | Live meeting capture and notes |
| [F-004](F-004-action-items.md) | Action items |
| [F-005](F-005-contacts-network.md) | Contacts and network |
| [F-006](F-006-initiatives-platforms.md) | Initiatives and platforms |
| [F-007](F-007-email-calendar.md) | Email and calendar |
| [F-008](F-008-corporate-systems.md) | Corporate systems |
| [F-009](F-009-network-graph.md) | Network graph and diagrams |
| [F-010](F-010-vector-search.md) | Vector and hybrid search |
| [F-011](F-011-web-ui.md) | Web UI |
| [F-012](F-012-mcp-server.md) | Fathom as an MCP server |
| [F-013](F-013-approval-policy.md) | Owner-defined approval policy |
| [F-014](F-014-configuration.md) | Configuration |
| [F-015](F-015-cli-and-routines.md) | CLI and routines |
| [F-017](F-017-notes-import.md) | Import an existing notes archive |
| [F-018](F-018-weekly-digest.md) | Weekly "what changed" digest |
| [F-019](F-019-integration-plugins.md) | Integrations: connections (which MCP server does which job) and plugins (agents for your tools) |
| [F-020](F-020-received-files.md) | Files received about initiatives, platforms and communities |
| [F-021](F-021-worklog.md) | Worklog |
| [F-022](F-022-easy-agents.md) | Creating and sharing agents easily |
| [F-023](F-023-communities.md) | Communities: communities of practice, guilds, recurring forums |
| [F-024](F-024-wiki-health.md) | Wiki health and evaluation |
| [F-025](F-025-claims.md) | Facts with provenance and time |
| [F-026](F-026-code-sources.md) | Repositories as sources |
| [F-027](F-027-code-analysis.md) | Functional and technical analysis of code |
| [F-028](F-028-mcp-write.md) | Coding agents file back (MCP write group) |
| [F-029](F-029-gardener.md) | Gardener: nightly consolidation and schema proposals |
| [F-030](F-030-themes.md) | Themes from graph communities |
| [F-031](F-031-graph-time-search.md) | Graph- and time-aware search |
| [F-032](F-032-intake-forgetting.md) | Wider intake and forgetting |
| [F-033](F-033-setup-check.md) | Setup check and guided first run |
| [F-034](F-034-dummy-mode.md) | Dummy mode: run with no model and no MCP server |
| [F-035](F-035-login-service.md) | Login service: Fathom runs at login and restarts after a crash |
| [F-036](F-036-offline-capture.md) | Offline capture on the phone (withdrawn: Fathom answers only the computer it runs on) |
| [F-037](F-037-mail-capture.md) | Capture from email: tagged mails from your safe senders become to-dos, notes and ideas |
| [F-039](F-039-capture-review.md) | Review queue for captures: with **Review captures first** on, mailed captures wait in Waiting for you to be accepted, edited or rejected |
| [F-040](F-040-typed-subject-tags.md) | Typed subject tags: `[fathom task]`, `[fathom idea]`, `[fathom note]`, `[fathom log]` name the kind of an emailed capture |
| [F-042](F-042-remote-agents-a2a.md) | Remote agents over A2A: hand a task to a trusted agent elsewhere, in chat or as a workflow step (Settings → Agents → Remote agents) |
| [F-043](F-043-agent-workflows.md) | Agent workflows as a graph: chains of agents with branches and approval stops, described in a chat or drawn in Settings → Workflows, with versions and schedules (`fathom workflow`) |
| [F-052](F-052-token-limits.md) | Token limits and running costs: what each agent costs, limits per request and agent, a monthly cap per model, and a question to you when one is reached |
| [F-051](F-051-monitoring.md) | Monitoring: every agent run step by step in LangSmith, off until you turn it on (Settings → Monitoring, `fathom monitoring`) |
| [F-050](F-050-own-naming-styles.md) | Your own naming styles: the words the screens use, as files you edit in Settings → Appearance and can share |
| [F-049](F-049-status-publish.md) | Publish a status page to your team's wiki from its dashboard, after a preview (`fathom publish-status`) |
| [F-048](F-048-issue-todos.md) | Two-way issue to-dos: done in the tracker ticks the to-do; ticked here offers to move the issue (Settings → Integrations → Issue to-dos) |
| [F-038](F-038-calendar-capture.md) | Calendar capture from email: `[fathom event] …` waits in Waiting for you, then **Add to calendar** |
| [F-041](F-041-mail-attachments.md) | Attachments from captured mails: files on a mailed capture are kept in the vault and linked from it (Settings → Capture from email → Keep attachments) |
| [F-047](F-047-one-on-ones.md) | 1:1 pages: what they owe you, what you owe them, last time and an agenda, for each person you meet often (People, `fathom one-on-one`) |
| [F-046](F-046-decision-log.md) | Decision log: decisions from meeting notes and `decision: …` captures, listed on every initiative, platform and community page, on Progress and with `fathom decisions` |
| [F-045](F-045-agent-dry-run.md) | Agent dry run: see what an agent would read, call and write, with the decision a real run would get, without letting it act |
| [F-044](F-044-outside-content-guard.md) | Outside-content guard: after a chat reads a mail, a web page or other outside text, anything that sends or changes things outside the vault asks you; the clipper connects to the address it checked |

**Rule:** a spec describes *what* the user gets and *what it touches*. Shared mechanisms are described once, in [architecture](../architecture/overview.md), and specs link to them.
