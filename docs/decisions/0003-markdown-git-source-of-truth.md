# ADR-0003: Markdown files under git are the source of truth

- **Status:** Accepted
- **Date:** 2026-12-04

## Context
The owner wants to own their data, version it, and be able to read it without the product.

## Decision
The vault is local markdown in its own git repository. Every agent session ends with a commit. Indexes and graphs are derived from the markdown and can be rebuilt.

## Alternatives considered
A database as the primary store: harder to read and edit by hand, and it ties the data to the product.

## Consequences
Any change can be undone. Concurrent edits by the owner have to be handled (commit owner edits first, then make targeted edits).
