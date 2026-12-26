# ADR-0012: Docker deployment with external mounts

- **Status:** Accepted
- **Date:** 2026-12-05

## Context
From plan 1C, Fathom runs things on a schedule (routines, then `fathom serve` for the web app). Something must stay running, with the right Python, the right libraries and a clean boundary around what it can touch. The owner's knowledge must never be locked inside a container. Built in plan 1C (its first task).

## Decision
Ship **one image and a `compose.yaml` with two bind mounts**. The container holds no state.

- **The vault** goes to `/vault`: pages, raw sources, git history and `.index/`.
- **The Fathom home** goes to `/fathom-home`, with `FATHOM_HOME=/fathom-home`: config, `.env`, agents, approvals and checkpoints.
- **Local models** (for example an Ollama server on the host) are reached through `host.docker.internal`.
- **On Linux**, the container runs as the host user, so files in the vault keep the owner's ownership.
- **Interactive commands** use `docker compose run --rm fathom ...`, with a shell alias so that `fathom` still works.
- **The long-running service** (the scheduler, and later `fathom serve`, published on `127.0.0.1` only) uses `docker compose up -d` with a restart policy.

**Open points, as ruled in plan 1C (Task 1):**

- **MCP servers that run as local processes.** The image bundles **no MCP servers**. Under Docker an MCP server is reached over the network (a `url` entry in `mcp.json`, streamable HTTP; a server on the host is at `host.docker.internal`), or the owner extends the image with the server's runtime (for example Node for an `npx` server). Fathom itself has no code for any provider, so nothing in the image depends on which servers the owner uses.
- **Chrome DevTools on the host.** The same rule applies: `chrome-devtools-mcp` is not in the image. The owner either runs Fathom with the plain `uv` install for web-system work (the server then attaches to a Chrome profile on the host directly), or extends the image with Node and `chrome-devtools-mcp` and points it at a Chrome on the host started with remote debugging. In both cases the owner logs in to each portal personally in that Chrome profile, and the agent never types credentials. Neither setup has been tried yet; it is on the owner's live-check list.

**Running the service.** `docker compose up -d` runs `fathom serve`. It runs as PID 1 under `init: true`; `docker compose stop` sends SIGTERM, and Fathom stops scheduling and waits for a running routine to finish (`stop_grace_period: 5m`, after which Docker kills it). Cron times in `config.yaml` are in the container's local time, which is **UTC** unless `TZ` is set in the service's `environment:` in `compose.yaml`. Create the vault and home folders on the host before the first `docker compose up`, or Docker creates them owned by root.

## Alternatives considered
- **The plain `uv` install.** It keeps working and stays supported. It is the simplest option while nothing has to stay running. It does not give a clean boundary or a restart policy for the scheduler.

## Consequences
- Docker pays off once something must stay running, so it is built with 1C, not before.
- The vault and the home survive any container rebuild, and the owner can still open the vault in Obsidian or git.
- The `/vault` and `/fathom-home` paths become fixed in the image, so the configuration must work with them.
- The two open points above were answered in plan 1C: no MCP servers in the image; reach them over the network or extend the image.
