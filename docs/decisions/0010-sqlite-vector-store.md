# ADR-0010: SQLite with sqlite-vec as the embedded vector store

- **Status:** Accepted (supersedes [ADR-0005](0005-lancedb.md))
- **Date:** 2026-12-04

## Context
Search (F-010) needs an embedded store with vector and keyword search. ADR-0005 chose LanceDB. Since version 0.26, LanceDB ships no package for Intel Macs, which is the owner's machine: installing it means compiling it from Rust source (20+ minutes, a Rust toolchain, and fragile), or pinning version 0.25.3, a year old.

## Decision
One SQLite file, `vault/.index/index.sqlite` (gitignored), behind the existing `VectorStore` interface:
- **Vectors:** the `sqlite-vec` extension (a `vec0` table with cosine distance; exact nearest-neighbour search).
- **Keywords:** SQLite's built-in FTS5 full-text index, with `unicode61 remove_diacritics 2`, so "Joao" finds "João".
- **Hybrid search:** both result lists are merged with reciprocal rank fusion in Fathom's own code.

## Alternatives considered
- LanceDB, latest: no Intel Mac package; compiles from source.
- LanceDB pinned to 0.25.3: works, but frozen on an old release.
- Chroma: heavy dependencies; weaker keyword search.
- Qdrant or pgvector: need a server.

## Consequences
Installs everywhere with small packages, and SQLite is already part of Python. Search is an exact scan, which is fast for a personal knowledge base (tens of thousands of chunks) but would need an approximate index at much larger sizes. The `VectorStore` interface stays, so LanceDB can be added later as a second implementation.
