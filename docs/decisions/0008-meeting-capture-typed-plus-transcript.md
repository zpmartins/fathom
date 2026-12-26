# ADR-0008: Meeting capture: typed comments plus an optional transcript

- **Status:** Accepted
- **Date:** 2026-12-04

## Context
The owner wants to drop quick comments during meetings and get complete notes with who said what.

## Decision
v1 records the owner's timestamped comments (no LLM during capture) and optionally merges a platform transcript with speaker names. Gaps are closed by a clarify loop of questions to the owner.

## Alternatives considered
Recording audio locally with transcription and speaker separation: works for any meeting, but heavy, and needs everyone's consent. Planned as F-016.

## Consequences
Fast and works anywhere. Attribution quality depends on a transcript or on the owner's answers.
