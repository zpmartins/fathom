# ADR-0015: The web UI's names are a choice; the vault's names are fixed

- **Status:** Accepted; extended by [ADR-0019](0019-naming-styles-are-data-files.md) (styles are files, and users can add their own)
- **Date:** 2026-12-09
- **Since then:** three more built-in styles, each with its own picture: Galaxy, Epic quest and Pirates (2026-12-29)

## Context
The vault uses *initiatives*, *platforms* and later *communities* (F-006, F-023). Those words fit some organisations and not others, and some people want a vocabulary of their own, such as a nautical one (expeditions, ships, crews, ports of call, guilds). Renaming folders or fields per user would break links, agents and existing vaults.

## Decision
The names shown in the web UI come from one table, `web/src/naming.ts`, with three styles picked in Settings → Appearance and kept in the browser (`fathom-naming`): **plain** (the default: goals, projects, to-dos, groups), **formal** (initiatives, platforms, communities, configuration) and **nautical** (expeditions, ships, crews, destinations, ports of call, guilds, Watch, Captain's log). Only labels change. The vault, the API, the CLI and agent prompts keep the formal names. A view may exist in one style only when it is a picture of that style's metaphor (the nautical fleet map).

## Alternatives considered
- **Rename in the vault:** breaks links and every agent and skill that names the folders.
- **One fixed vocabulary:** simpler, but it suits only some users.

## Consequences
Every new screen takes its words from `naming.ts`, and the end-to-end checks open every screen in each style. Documentation uses the formal names, with the other two given where a user sees them.
