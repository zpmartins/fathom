# ADR-0013: The web UI runs inside `fathom serve`

- **Status:** Accepted (amended by [ADR-0017](0017-local-only-web-server.md): loopback callers and local host names only)
- **Date:** 2026-12-06

## Context
F-011 puts the web server in `fathom serve`, which already runs the routine scheduler (APScheduler, in-process). Either the two share one process, or the web UI gets its own command.

## Decision
One process. `fathom serve` runs the scheduler and the web UI (uvicorn on a background thread, `127.0.0.1:8765` by default). `--no-web` runs the routines only.

The web server keeps one `FathomSession`. Its SQLite connection is used by one thread at a time: turns run one after another, and a read that arrives during a turn answers with its last result, marked `busy`. Each scheduled routine opens its own session, as before. The vault lock (per process and per thread) keeps a web turn, a routine and `fathom chat` from committing each other's half-done edits, and the checkpoints in `state.sqlite` are shared, so an approval a routine raised can be answered in the web UI and the routine continues there.

## Alternatives considered
A separate `fathom web` command: two long-running processes to start, keep alive and put in Docker, for no gain, since the vault lock already copes with several writers.

## Consequences
One command and one container serve everything; `compose.yaml` publishes the port on the host's localhost only. A long web turn does not delay a routine beyond the vault lock, but routines and web turns still take the vault one at a time. Stopping `fathom serve` lets a running web turn and a running routine finish first.
