# ADR-0005: LanceDB as the embedded vector store

- **Status:** Superseded by [ADR-0010](0010-sqlite-vector-store.md)
- **Date:** 2026-12-04

## Context
Semantic search is needed. The owner runs everything locally, as a single user.

## Decision
LanceDB, embedded in `vault/.index/` (gitignored), with hybrid vector and full-text search, behind a `VectorStore` interface.

## Alternatives considered
Chroma (popular, weaker hybrid search); Qdrant or pgvector (needs a server); qmd (CLI or MCP, less integrated).

## Consequences
No server to run. The index can be thrown away and rebuilt. The store can be swapped through the interface.
