# ADR-0014: Integrations are plugins over MCP, never core code

- **Status:** Accepted; amended by [ADR-0018](0018-platform-independent-connections.md) (no plugin per service any more)
- **Date:** 2026-12-10

## Context
The owner works with Outlook (mail and calendar), Microsoft Teams, Jira and Confluence (F-019). Each could be connected by writing a client for its API in Fathom's core, or by using an MCP server that already exists for the service. The owner set the rule on 2026-12-10: every integration is a plugin, never hard-wired into core, and connects through an existing MCP server for the service where one exists.

## Decision
An integration is a **plugin**: a folder of data in `src/fathom/resources/plugins/<name>/` (`plugin.yaml`, plus optional `agents/<agent>.yaml`) that declares the MCP servers to add to Fathom's MCP hub, the secrets they need, the approval rules (reading allowed, sending, creating and changing asks, deleting denied) and any agent of its own. `core/plugins.py` turns a plugin on or off (`plugins:` in `config.yaml`, `fathom plugins`, Settings → Integrations); turning it off removes its servers, rules and agents again and keeps the secrets. Core code never names a vendor. Where core needs a capability that a plugin provides (for example downloading an attachment for F-020), the plugin declares which of its tools provides it (`downloads:`), and core calls that tool through the hub.

## Alternatives considered
- **Built-in clients for each service:** more code to maintain and secure, vendor names in core, and a release for every API change.
- **Ask the owner to add MCP servers by hand:** works today through `mcp.json`, but leaves the approval rules and agents to each user, and gives no one-step on and off.

## Consequences
Adding a new work tool is a new plugin folder and tests, not core code. Fathom depends on third-party MCP servers (Softeria's `ms-365-mcp-server`, Atlassian's Rovo server, `mcp-atlassian`), whose tool names are matched in the plugin data; none has been tested live yet. A plugin's tool names going stale fails closed (more approvals asked), not open.
