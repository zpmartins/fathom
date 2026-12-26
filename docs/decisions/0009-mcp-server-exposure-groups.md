# ADR-0009: Expose Fathom over MCP in tool groups, read-only by default

- **Status:** Accepted
- **Date:** 2026-12-04

## Context
Other tools (Claude Desktop/Code, IDEs, agents) should be able to use the knowledge base.

## Decision
An MCP server (the official Python SDK) with `read`, `write` and `agents` groups. Only `read` is on by default. All calls go through the approval policy (`source: fathom-mcp`). When a call needs approval, it returns `pending_approval` and does not block.

## Alternatives considered
Expose everything: risky. A REST API only: not usable by MCP clients.

## Consequences
Safe by default. Agents can opt in to being exposed with `mcp_expose`.

**Update (2026-12-22):** the `agents` group is built. An agent call that stops for the owner answers `waiting_for_owner` with a thread id (read later with `agent_status`) rather than `pending_approval`, because the turn has started and goes on in Fathom once the owner answers. The request counts as outside text (F-044), so the turn asks before acting outside the vault.
