# 5. The harbour master's portal

*In which Fathom checks the tide tables and the berth bookings for Marina, and is never allowed to press the big red "Cancel all sailings" button.*

**You learn:** `fathom systems add`, `fathom secret set`, system pages and their limits, `http_request`, web portals through Chrome, `safe_actions`, and `fathom systems list`.

## The story

Two systems hold facts that Marina asks about every day:

- **Tide API** (`tides.harbour.example`): the tide heights. It's an API, with a key.
- **Harbour master's portal** (`portal.harbour.example`): the berth bookings. It's only a web portal. It has a search box, a "Next page" button, and a big red button called **Cancel all sailings**.

Marina wants Fathom to look things up in both, without ever seeing a password or touching that red button.

## Step 1: store the key, not in a page

```bash
fathom secret set TIDE_TOKEN
```

The key goes into `~/.fathom/.env` and is never shown again. Pages only ever hold the **name** `TIDE_TOKEN`.

## Step 2: register the tide API

```bash
fathom systems add
```

Fathom asks you, one at a time:

```
Name (lowercase, hyphens): tide-api
Base URL (https://...): https://tides.harbour.example/v2
Kind (api, web or mcp) [api]: api
Description (what it holds, how to search it): Tide heights per port. GET /tides?port=<code>&date=<yyyy-mm-dd>.
Name of the environment variable that holds the API key (for example CRM_TOKEN): ********
```

The variable name is hidden as you type, in case you paste the key itself by mistake. If you do, Fathom refuses it and tells you to store the key with `fathom secret set NAME` first. If no secret is set under the name yet, it asks you to confirm that it really is a name.

Fathom then shows the approval rules it proposes, and saves them if you agree. The page `wiki/systems/tide-api.md` holds the fence:

```yaml
---
name: tide-api
kind: api
base_url: https://tides.harbour.example/v2
auth: env:TIDE_TOKEN
paths: ["+/v2/tides", "-/v2/admin"]
methods: [GET]
max_requests: 5
---
```

- **`+`** paths are allowed and **`-`** paths are blocked. `+/v2/tides` allows `/v2/tides` and `/v2/tides/lisbon`, but not `/v2/tides-secret-archive`.
- **`max_requests: 5`** caps calls per question. Going over raises the call to "ask".

## Step 3: ask

```
> What's high tide in Lisbon tomorrow, and is the basement safe?
```

The **corp-systems** agent calls `http_request` with a GET on `/v2/tides?port=LIS&date=...`. That GET is inside the fence, so it runs without asking. The answer comes back with the source saved:

```
High tide in Lisbon is at 14:32, at 3.9 m [[tide-api]]. The basement floods
above 3.6 m [[high-tide-flooding]], so: no, wear boots. 🥾
```

## Step 4: the fence holds

Suppose an agent gets clever, or a page tells it to try something. Here is what happens:

| The agent tries | Result |
|---|---|
| `https://tides.harbour.example.evil.test/...` | asks you, and is refused even if you say yes: wrong host |
| `http://` instead of `https://` | asks you, and is refused even if you say yes |
| `/v2/tides/../admin`, `%2e%2e/admin` or `/v2//admin` | asks you, and is refused even if you say yes |
| `/v2/admin/users` | asks you first: `-/v2/admin` is blocked |
| `/v2/tides-secret-archive` | asks you first: `+/v2/tides` stops at the slash |
| a redirect to another host | not followed |
| a POST to `/v2/tides` | asks you first |
| a 6th call in one question | asks you first (`max_requests: 5`) |

"Asks you" is the default. Set `over_limit: deny` on the page to block these calls instead.

The key is added to each request from `.env`. If it ever appears in a reply, you see `***` instead.

## Step 5: the web portal

For a portal, Fathom drives Chrome through the `chrome-devtools` server in `mcp.json`. **You log in yourself**, in the Chrome profile that server uses. Fathom never types a password.

```bash
fathom systems add
```

```
Name (lowercase, hyphens): harbour-master
Base URL (https://...): https://portal.harbour.example
Kind (api, web or mcp) [api]: web
Description (what it holds, how to search it): Berth bookings. Search box on /berths; results are paged.
```

Then edit the page to set the fence for clicking:

```yaml
---
name: harbour-master
kind: web
base_url: https://portal.harbour.example
paths: ["+/berths"]
safe_actions: ["Search", "Next page"]
max_pages: 4
explore_mode: free
---
```

Now ask:

```
> Is berth 7 free on Saturday for the Christmas ferry?
```

```mermaid
flowchart TD
  nav[Open /berths] --> snap[Read the page:<br/>buttons by label]
  snap --> s{Which button?}
  s -->|Search| ok1[clicked freely:<br/>in safe_actions]
  s -->|Next page| ok2[clicked freely:<br/>in safe_actions]
  s -->|Cancel all sailings| ask[asks you first]
  ok2 --> pages{More than 4 pages?}
  pages -->|yes| ask
  nav -.->|a page that leaves<br/>portal.harbour.example| ask
```

`explore_mode` sets how freely Fathom may click:

- **`step`** asks you before every navigation.
- **`read-only`** asks before every click that isn't in `safe_actions`.
- **`free`** keeps only the limits.

Whatever the mode, a page outside the system always asks you.

A web page can't easily trick Fathom either. If the page's list of buttons is garbled, for example two buttons claiming the same id, Fathom can't be sure which button is which, so it asks you. Fathom trusts the labels the page shows, though, so list only buttons that are harmless wherever they appear.

## Step 6: check your systems

```bash
fathom systems list
```

You get a table with one row per system: its name, kind, address, and whether its key is set. You never see the key itself. A page with a problem, such as a pasted secret, is reported here too.

## Behind the scenes

```mermaid
sequenceDiagram
  participant A as corp-systems agent
  participant G as Limit gate
  participant H as http_request
  participant API as tides.harbour.example
  A->>G: GET /v2/tides?port=LIS on tide-api
  G->>G: host ok, https ok, path inside +/v2/tides,<br/>GET, call 1 of 5
  G->>H: allow
  H->>API: GET with Authorization: Bearer (from .env)
  API-->>H: 200 tide table
  H-->>A: result, any secret shown as ***
```

## Try it yourself

Register one read-only internal API with `max_requests: 3` and a `-` path for its admin area. Ask a question that needs four calls, and watch the fourth one ask you.

Next: [ship's bells](06-ships-bells.md).
