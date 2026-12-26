# ADR-0001: Use the LLM Wiki pattern (compiled knowledge) instead of plain retrieval (RAG)

- **Status:** Accepted
- **Date:** 2026-12-04

## Context
Knowledge comes from many sources and grows every day. Plain RAG rediscovers it on every question and never accumulates understanding.

## Decision
Follow Karpathy's LLM Wiki: immutable raw sources, an agent-maintained wiki of linked markdown pages, and a schema file (`AGENTS.md`), with ingest, query and lint operations.

## Alternatives considered
Plain RAG over raw documents: simpler, but the knowledge is never organised and readers can't browse it. A graph database as the primary store: structured, but not human-readable or editable.

## Consequences
The knowledge stays readable and browsable, for example in Obsidian. Agents must keep the pages consistent, and lint is required. Search (ADR-0010) supplements the wiki; it does not replace it.
