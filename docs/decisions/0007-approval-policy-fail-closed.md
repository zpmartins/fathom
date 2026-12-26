# ADR-0007: One owner-defined approval policy; unknown tools need approval

- **Status:** Accepted
- **Date:** 2026-12-04

## Context
Agents use many tools from many MCP servers and systems. Tool names vary, and new ones appear.

## Decision
One `approvals.yaml` decides allow, ask or deny for every call, with rules on tool, source, agent and argument conditions, plus per-system exploration limits. Default `ask`. When rules are equally specific, deny beats ask, and ask beats allow. It is enforced by middleware and by `interrupt_on` generated from the policy.

## Alternatives considered
`interrupt_on` lists inside each agent: scattered, and new tools silently run freely.

## Consequences
Safe by default. The owner can see and change everything in one place. There are some extra prompts until the owner adds allow rules (made easier by "always allow").
