# F-008: Corporate systems (API and web)

| | |
|---|---|
| **Status** | Shipped (with Settings → Systems in the web UI; the live Chrome DevTools check is open) |
| **Phase** | 1 |
| **Depends on** | F-013, F-014 |

## Summary
The owner registers a corporate system by giving its URL and a description of it. Fathom then queries the system: through its API when there is an API key, or by navigating its web portal through Chrome DevTools. Each system has its own limits, set by the owner.

## Why
Much of the owner's project data lives in internal systems. Some have APIs and others are only web portals.

## User stories
- As the owner, I say "connect to the HR portal". Fathom asks for the URL, a description and the kind of system, then saves it.
- As the owner, I ask "what's the budget status of Atlas in the finance system?" and get an answer with the source saved.
- As the owner, I decide how freely Fathom may explore each system.

## Behaviour
1. **Register.** `fathom systems add` or Settings → Systems in the web UI asks for the URL, a description (what the system holds, its pages or endpoints, how to search it) and the kind (`api|web|mcp`). It writes `wiki/systems/<name>.md` with:
   - `base_url`, `kind`
   - `auth: env:<VAR>` (for `api`)
   - the exploration limits: `hosts`, `paths`, `methods`, `safe_actions`, `max_pages`/`max_requests`, `explore_mode`

   See [approval policy](../architecture/approval-policy.md#limits-on-exploring-external-systems) for these limits. It also proposes default approval rules for the system, and saves them if the owner agrees. The page is committed to the vault. For `auth` it asks for the **name** of the environment variable, never the key; a pasted key is refused (store it with `fathom secret set NAME`).

   A system page is a setting, so **only the owner writes one**: agent writes, edits and deletes under `wiki/systems/` are denied by a locked rule. Asked in chat to connect a system, the `corp-systems` agent proposes the name, kind, URL, secret name, description and limits in its report, and the owner adds it in Settings → Systems or with `fathom systems add`.
2. **API systems:** the `http_request(system, method, path, params, body)` tool works only with registered base URLs, and adds the auth header from `.env` (`auth_header`, default `Authorization`; `auth_scheme`, default `Bearer`). It never follows a redirect, and the secret value is masked (`***`) in everything it returns.
3. **Web systems:** Chrome DevTools MCP, attached to a dedicated Chrome profile.
   - **The owner logs in personally.** The agent reuses the session and never types credentials.
   - The agent navigates using the system page's description.
   - The current page is read from Chrome before every decision; a click is checked against `safe_actions` by the label the snapshot gives the clicked element. See [web systems](../architecture/approval-policy.md#web-systems).
4. **MCP systems:** the system's own MCP server, added to `mcp.json`.
5. Results are saved with `save_source(kind="corporate")`, so pages can cite them.

### The flow in one picture

```mermaid
flowchart LR
  reg[Owner: fathom systems add<br/>or Settings → Systems] --> page[wiki/systems/name.md<br/>limits + auth: env:NAME]
  page --> kind{kind}
  kind -->|api| http[http_request<br/>registered host only, https,<br/>no redirects, path fence,<br/>max_requests]
  kind -->|web| chrome[Chrome DevTools wrapper<br/>URL from list_pages,<br/>safe_actions by label,<br/>max_pages, explore_mode]
  kind -->|mcp| mcp[the system's MCP server<br/>source system:name]
  http --> gate{{limit gate:<br/>only tightens}}
  chrome --> gate
  mcp --> gate
  gate --> result[result with secrets as ***]
```

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom systems list`, `fathom systems add`, chat |
| Web UI | Settings → Systems: each system with its address, key status (never the key) and limits; **Connect a system** registers one as `fathom systems add` does (a pasted key is refused and never echoed; a secret name not yet set must be confirmed) and saves the suggested approval rules if you leave the box ticked. Limits and the description are changed on the page itself (Notes). Chat. |
| MCP | via `ask` / `run_agent` (agents group) |

## What it touches
- **Vault:** `wiki/systems/`, `raw/corporate/`.
- **Agents:** `corp-systems`. Tools: `http_request`, the Chrome DevTools MCP.
- **Configuration:** `.env` keys, the `chrome-devtools` entry in `mcp.json`.
- **Approvals:**
  - `system:<name>` rules
  - non-GET requests: `ask` by default
  - web actions that change something: `ask` by default
  - navigating outside the system's `hosts`/`paths`: `ask`

## Acceptance criteria
Tests: `tests/test_acceptance_phase1c.py` (`test_f008_*`).

- [x] `http_request` refuses URLs outside registered systems.
- [x] Under the default policy, a web `click` that is not in `safe_actions` is interrupted for approval.
- [x] No secret value ever appears in `wiki/systems/*.md`, logs or git. (Checked for every `.env` value across `wiki/systems/`, `audit.jsonl`, `git log -p --all`, every tool result the model saw and the CLI output.)
- [x] `max_pages` is enforced: going over the limit triggers `ask`.
- [ ] Live: a real `chrome-devtools-mcp` session has the tool names Fathom expects, its `list_pages` output gives the current URL, and its `take_snapshot` labels match `safe_actions` (`test_live_chrome_devtools_session`, `-m llm` with `FATHOM_LIVE=1`; not yet run).
