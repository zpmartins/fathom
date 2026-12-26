# ADR-0016: One owner setting per MCP tool; only the owner changes settings

- **Status:** Accepted
- **Date:** 2026-12-17

## Context
MCP tools were decided by glob rules in `approvals.yaml` (`*search*` allow, `*send*` ask, `*delete*` deny), shipped by the defaults and the integration plugins. A glob decides tools the owner has never seen: a server that adds `search_and_forward` gets it allowed, and a server that changes what an allowed tool does keeps it allowed. The owner should see every tool an MCP server offers and choose, per tool, whether it runs, asks or is blocked, with a tool not set always asking.

Separately, agents could reach some settings: a system page in `wiki/systems/` (where a secret is sent) could be written with the owner's approval, and nothing stopped a third-party MCP tool (a file server, a browser) from being pointed at the Fathom home or at Fathom's own web API. Only a human should change settings.

## Decision
1. **Inventory.** Fathom records every tool an MCP server offers whenever it starts the server (a session's hub, Settings → Test, `fathom mcp-servers test`) in `<home>/mcp_tools.json`: name, description, a fingerprint of description and input schema, first and last seen.
2. **One setting per tool.** The owner sets each tool to `allow`, `ask` or `deny` (Settings → MCP servers, `fathom mcp-servers set`, or an "always" answer to a prompt). For a call whose source is `mcp:<server>`, that setting decides. A tool with no setting asks. A setting covers the tool's fingerprint at the time: a changed tool asks again until the owner chooses (a blocked one stays blocked). Inside a corporate system (`system:<name>` source) the system's rules decide, but a blocked tool stays blocked.
3. **`approvals.yaml` can still tighten, not loosen.** A `deny` rule blocks an MCP tool whatever its setting, and an `ask` rule with a `when` condition still asks for the calls it matches. `allow` rules and unconditional `ask` rules for MCP sources become suggestions, shown next to each tool and applied only when the owner presses **Use suggestions**.
4. **Human-only settings, enforced as locked rules.** The approval middleware denies, for every tool call from every source: agent writes, edits and deletes under `wiki/systems/` (was: ask); any call whose arguments name the Fathom home or an agents folder (paths resolved, symlinks followed, `/vault/...` mapped to the real folder); and any call whose arguments, or the target system's `base_url`, name Fathom's own web server. Nothing in `approvals.yaml` and no answer loosens them.

## Alternatives considered
- **Exact per-tool rules in `approvals.yaml`.** One policy file, but rules of equal specificity resolve to the stricter, so a glob `*delete*` deny and an exact allow would fight, "not configured" would have no clear meaning, and the file would hold a machine-written inventory. Rejected.
- **Seeding settings from the existing rules.** Quicker set-up, but then a tool would be "configured" without the owner choosing. Kept as an explicit button (**Use suggestions**) instead.
- **Keeping `ask` for system pages.** A human approves each write, but the page's content is still written by an agent that read untrusted mail. Settings are to be changed by humans only. Rejected; `corp-systems` now proposes a system in its report.
- **Sandboxing third-party MCP servers away from the home.** Not possible from Fathom (they are separate programs). The argument check is the part Fathom controls; it fails closed.

## Consequences
- Upgrading: MCP tools that ran freely under glob `allow` rules now ask until the owner sets them (one click per server with **Use suggestions**). The CHANGELOG says so.
- The prompt and the audit show MCP decisions as `tool setting: <value>` or `tool setting: not set`.
- `corp-systems` can no longer write system pages; the owner adds them in Settings → Systems or with `fathom systems add`.
- The settings guard can refuse a harmless call that mentions the home's path (for example a note quoting `~/.fathom/config.yaml`); that is the fail-closed side, and the owner can do it by hand.
- A tool's setting must be reviewed after a server update changes its description; until then it asks.
