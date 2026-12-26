# F-013: Owner-defined approval policy

| | |
|---|---|
| **Status** | In progress (Phase 1 part and Settings → Approvals shipped; MCP server write and agent tools to come) |
| **Phase** | 1 (Settings screen in phase 2) |
| **Depends on** | F-002 |
| **Decisions** | [ADR-0007](../decisions/0007-approval-policy-fail-closed.md), [ADR-0016](../decisions/0016-mcp-tool-settings-and-human-only-settings.md) |

## Summary
The owner decides, for every tool, whether it runs freely, needs approval, or is blocked. This includes how far each external system may be explored.

## Why
Principle 2: human in control. Different tools and systems need different levels of trust, and only the owner can decide them.

## User stories
- As the owner, I see every tool Fathom can use and what happens when each one is called.
- As the owner, I change a tool between allow, ask and deny with one click.
- As the owner, when I approve something, I can choose "always allow this" so I'm not asked again.
- As the owner, I limit an external system to certain domains, paths, methods and a page budget.
- As the owner, I test "what would happen if agent X called tool Y with these arguments?".
- As the owner, I see every tool each MCP server offers and choose for each one: run, ask me, or block. A tool I have not set always asks, and so does one whose description changed since I set it.
- As the owner, I know that no agent can change my settings: only I can, in Settings, the CLI or an editor.

## Behaviour
The full mechanism is in [approval policy](../architecture/approval-policy.md). It covers `approvals.yaml`, the rules and their precedence, `when` conditions, [one setting per MCP tool](../architecture/approval-policy.md#mcp-tools-one-setting-per-tool), [the locked rules that keep agents away from settings](../architecture/approval-policy.md#agents-never-change-settings), system exploration limits, and enforcement. A picture guide is in [setting what MCP tools may do](../guide/mcp-tool-settings.md).

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom approvals list`, `fathom approvals tools [--agent]`, `fathom approvals explain <tool> [--source] [--agent] [--args]`, `fathom approvals set <tool> <allow|ask|deny> --source <builtin|custom|mcp:<server>|system:<name>> [--agent]`; `fathom mcp-servers test [server]` (start, record the tools, show what each gets), `fathom mcp-servers tools [server]`, `fathom mcp-servers set <server> <allow|ask|deny|unset> <tool>...`; a comment after any approval choice |
| Web UI | Settings → Tool decisions: every tool of every agent with its decision on one page, MCP tools settable on the row. Settings → Approvals: the default and every rule in `approvals.yaml` as an editable table (source, tool, agent, condition, decision; add, change, remove; filter), the built-in locked rules, and **Try a call**, which shows what the saved rules decide for a tool, source, agent and arguments, and which rule decides it. Saving edits the file in place, keeping its comments, and is refused if the file changed since it was opened (such as by an "always" answer). The approval prompt has always-allow and always-deny. Settings → MCP servers lists every tool each server offered when it last started, with **Run / Ask me / Block** per tool, its state (*not set, asks*, *changed, asks*, *no longer offered*), what the approval rules suggest, **Use suggestions** and **Set the rest to Ask me**. A note at the top of Settings says only the owner changes settings. (Not built: one screen listing every bound tool of every source, as `fathom approvals tools` does.) |
| MCP | (none, so policy can't be changed from outside: Fathom's MCP server has no settings tool, and its token does not open the web API) |

## Acceptance criteria
- [x] A tool with no matching rule is set to `ask`.
- [x] When two rules are equally specific, `deny` beats `ask`, and `ask` beats `allow`.
- [x] "Always allow" writes a rule that the owner can see, and it applies from the next call. (An always-* choice replaces any rule with the same tool, source and agent. If a more specific rule still wins, the audit log says so. A `locked:` prompt offers no always-* choice, because the saved rule would cover the whole tool; an always-* answer sent anyway counts for that call only. Changes under `wiki/systems/` are denied, not asked, since 2026-12-17.)
- [x] Policy changes apply without a restart.
- [ ] The policy applies the same way to the orchestrator, every subagent and calls from Fathom's MCP server. (Orchestrator and subagents, including `general-purpose`, are done and tested. The MCP server comes in Phase 2.)
- [x] Every discovered tool is shown with its decision: `fathom approvals tools` lists builtin and custom tools, every tool of every MCP server an agent binds, and corporate system tools, by source (`test_f013_every_discovered_tool_is_shown_with_its_decision`).
- [x] Approving or rejecting can carry a comment: the agent gets it, the audit log records it, and it counts as an owner answer for working notes.
- [x] System limits (hosts, paths, methods, `max_pages`, `max_requests`, `explore_mode`) only ever make a decision stricter.
- [x] Settings → Approvals in the web UI: edit the rules and the default, see the locked rules, try a call (`tests/test_web_governance.py`, and the browser check in `web/e2e/`).
- [x] Saving rules keeps the file's comments, from the web UI, `fathom approvals set`, `fathom systems add` and "always" answers alike.
- [x] Every tool an MCP server offers is recorded when the server starts (`mcp_tools.json`), with its description, a fingerprint and first and last seen (`tests/test_mcp_tools.py`).
- [x] Each MCP tool has its own setting (allow, ask, deny), set in Settings → MCP servers, with `fathom mcp-servers set` or by an "always" answer; a tool with no setting asks, whatever `approvals.yaml` allows; a `deny` rule still blocks; a tool changed since it was set asks, unless it was blocked; Block also holds when the tool is called inside a corporate system (`tests/test_mcp_tools.py`, `tests/test_web_settings.py`, `web/src/test/mcptools.test.tsx`).
- [x] Agents cannot change settings: writes to system pages are denied, and any call naming the Fathom home, an agents folder or Fathom's web server is denied, whatever the rules or an answer say (`tests/test_settings_guard.py`).
