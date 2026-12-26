# F-049: Publish a status page

| | |
|---|---|
| **Status** | Shipped (live check open) |
| **Phase** | 4 (real use) |
| **Depends on** | F-006 (initiatives and platforms), F-023 (communities), F-013 (MCP servers), F-019 (connections), F-046 (decision log) |
| **Decisions** | [ADR-0018](../decisions/0018-platform-independent-connections.md) |

## Summary
An initiative's, platform's or community's dashboard gets a **Publish** card: **Publish status…** shows the exact status report that would be sent, and **Publish** sends it to your team's wiki, creating a page the first time and updating it after. It works with any wiki or document tool that has an MCP server. `fathom publish-status kelp` shows it in a terminal; `--yes` sends it.

## Why
Stakeholders read status in the team's wiki, and the owner keeps it in Fathom. Copying it by hand every week is the step that slips, and copying the whole page would leak working notes.

## User stories
- As the owner, I publish Kelp's status on Friday with two clicks, and the page my manager watches is current.
- As the owner, I see exactly what leaves the vault before it does, and my working notes never do.

## Behaviour

```mermaid
flowchart LR
  p["wiki/initiatives/kelp.md"] --> r["Report: status, goal, milestones,<br/>## Status, ## Scope, ## Decision log<br/>(links plain, ids and markers dropped)"]
  r --> v["Preview on the dashboard"]
  v -- Publish --> c{"publish_page set?"}
  c -- no --> n["your create tool, in the default place<br/>id written back as publish_page"]
  c -- yes --> u["your update tool"]
```

1. **The report** (no model): `# <title>: status`, the RAG status with its date, trend and reason, the goal, a milestones table, then the page's `## Status`, `## Goal`, `## Objectives`, `## Scope` and `## Decision log` sections if present. Wikilinks become their text, to-do ids, provenance links, 📎 file links and generated-block markers are dropped. Every other section (`## Facts`, `## Working notes`, anything you add) is left out. It ends with *Published from Fathom on <date>*.
2. **You see it first.** The card's **Publish** sends the text you saw; if the page changed in between, nothing is sent and you are asked to look again. That press is the approval for the write.
3. **Where.** The first publish creates a page titled `<title>: status` in the place named by `publish_space:` in the page's front matter, else the connection's default place (a space, folder or parent page id, whatever your tool takes), and writes the new id back as `publish_page:` in one commit. Later publishes update that page. To publish into an existing page, set `publish_page:` yourself.
4. **Any wiki** ([ADR-0018](../decisions/0018-platform-independent-connections.md)): the **Status pages** connection (`publish.source`) names the MCP server, the tool that creates a page and the tool that updates one. A tool set to Block in Settings → MCP servers is not called.
5. **Dummy mode**: a dummy wiki, `<home>/dummy-published.json`, keeps what was published.

## Interfaces
| Interface | What the user does |
|---|---|
| Web UI | Settings → Integrations → **Connections → Status pages**; Dashboard → an initiative, platform or community → **Publish status…** → **Publish** (hidden while nothing is connected) |
| CLI | `fathom publish-status PAGE` (shows the report), `--yes` (sends it) |
| API | `GET /api/publish/preview?page=…`, `POST /api/publish {page, body}` |
| Config | `publish.source` ([configuration](../architecture/configuration.md#publishing-status-pages)); `publish_space`, `publish_page` in a page's front matter ([vault format](../architecture/vault-format.md)) |

## What it touches
- **Code:** `core/status_publish.py`; `core/connections.py` (the `publish` job), `core/config.py` (`PublishCfg`), `web/work_api.py`, `web/src/components/PublishCard.tsx`.
- **Vault:** `publish_page:` written to the page after the first publish.

## Acceptance criteria
- [x] The report holds the status parts and leaves the rest of the page out (`tests/test_status_publish.py`).
- [x] The first publish creates a page and records its id; later ones update it.
- [x] Nothing is sent when the page changed since the preview; a blocked tool is not called.
- [x] The connection's tools get the place, title and Markdown body.
- [x] The dashboard card previews and publishes (`publish.test.tsx`).
- [ ] Checked live against the owner's wiki (no live tests yet).

## Known limits
- The body is sent as Markdown; the wiki's MCP tool must accept it.
- No schedule: publishing is always a press, by design.
- **Upgrading from 0.1.0:** the settings and the two front matter keys had other names; the first `fathom` command renames them ([F-019](F-019-integration-plugins.md#upgrading-from-010)).
