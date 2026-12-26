# F-037: Capture from email

| | |
|---|---|
| **Status** | Shipped (live check open: the owner mails themself a tagged to-do through a real mail MCP server) |
| **Phase** | 4 (real use) |
| **Depends on** | F-018 (quick capture), F-019 (connections), F-021 (worklog) |
| **Decisions** | [ADR-0018](../decisions/0018-platform-independent-connections.md), [ADR-0017](../decisions/0017-local-only-web-server.md) |

## Summary
Mail yourself a to-do, note or idea with **`[fathom]`** in the subject, from your phone or any computer. Fathom checks your mailbox on a schedule and captures each such mail exactly as the Capture box would. Only mails from your **safe senders** are taken, and no model reads them.

## Why
Fathom answers only the computer it runs on ([ADR-0017](../decisions/0017-local-only-web-server.md)), so the phone can't reach it any more. Mail reaches it from anywhere. So a mail with a tag in its subject becomes a note, task or idea. Anyone can send a mail, so only mails from a list of safe senders count.

## Behaviour

```mermaid
sequenceDiagram
  participant You as You (phone, any mail app)
  participant Mail as Your mailbox (any MCP server)
  participant Fathom as Fathom on your laptop
  participant Vault as Vault (wiki/inbox.md)
  You->>Mail: mail to yourself<br/>"[fathom] Call Ana @Ana tomorrow"
  loop every 10 minutes (mail_capture.schedule)
    Fathom->>Mail: your list tool (word: fathom, since the last check)
    Mail-->>Fathom: id, subject, from, received, body
  end
  Fathom->>Fathom: tag in the subject? from a safe sender? seen before?
  alt from a safe sender
    Fathom->>Vault: to-do, note, idea or worklog line (one commit)
  else anyone else
    Fathom->>Fathom: skipped, remembered, never captured
  end
```

**What the subject says** (the same words as the Capture box):

| Subject | Becomes |
|---|---|
| `[fathom] Ask Ana about the budget @Ana by friday` | a to-do, owner Ana, due Friday |
| `[fathom] note: Ravi prefers invoices before the 5th` | a note; the mail's text is added after the subject |
| `[fathom] idea: a guild for the data people` | a note that starts "Idea:" (also with "idea:" in the Capture box) |
| `[fathom] log: Reviewed the rollout for 45m` | a worklog line |
| `[fathom]` with the text in the body | the body, read the same way |
| `[fathom task]`, `[fathom idea]`, `[fathom note]`, `[fathom log]` | that kind, with no prefix needed ([F-040](F-040-typed-subject-tags.md)) |

- **The tag** is found anywhere in the subject, in any case; `RE:`, `FW:` and `Fwd:` in front are dropped. Change it in Settings (`mail_capture.tag`).
- **Safe senders** (`mail_capture.safe_senders`): the only addresses a capture is taken from. With none, nothing is captured and the check says so. A tagged mail from anyone else is skipped, shown as skipped in Settings, and never looked at again. A sender's address can be forged, so keep the tag to yourself; a capture only ever lands in the inbox page as text.
- **When:** "tomorrow" and "by friday" count from when the mail arrived, not from when Fathom saw it.
- **Nothing in the mailbox changes.** The mail is not moved, flagged or deleted. Fathom remembers the mails it has seen in `mail-capture.json` in the Fathom home (hashes of their ids, 0600), so each one is captured once. A mail rule can move tagged mails to a folder of their own; the check reads all folders.
- **No model.** Fathom's own code calls one read tool of the mail MCP server; the text goes straight into the inbox page. A mail can't steer an agent, and the check works in a vault with no model key. In dummy mode it reads the dummy mailbox (below).
- **Review first (optional):** with **Review captures first** on (`mail_capture.review`), a capture waits in Waiting for you to be accepted, edited or rejected instead of being filed at once ([F-039](F-039-capture-review.md)).
- **The inbox routine leaves tagged mails from safe senders alone**, so the email agent does not also handle them. A tagged mail from anyone else (or one whose sender the listing does not give) is ordinary mail to it, since capture never takes it.
- **Blocked means blocked:** if the owner set the mail tool to Block in Settings → MCP servers, the check does not call it.
- **A server that is not there:** a `mail_capture.source` naming a server missing from `mcp.json` stops the check with a clear error, before any server starts.

## Where the mail comes from: any mail MCP server

Fathom is tied to no mail service. It reads mail through one read tool of the server you pick:

```mermaid
flowchart TB
  A{"Dummy mode on?<br/>(--dummy, FATHOM_DUMMY=1)"} -- yes --> D["The dummy mailbox<br/>dummy-mailbox.json in the Fathom home"]
  A -- no --> B{"mail_capture.source set?<br/>(Settings: Pick a mail server)"}
  B -- yes --> S["That MCP server from mcp.json<br/>its tool, arguments and field paths"]
  B -- no --> N["No mail source: the check says how to pick one"]
```

Add the server under Settings → MCP servers, then in **Capture from email** press **Pick a mail server** and give:

| Field | What | Example |
|---|---|---|
| MCP server | its name in `mcp.json` | `mail` |
| Tool that lists mail | as **Test** lists it | `search_emails` |
| Arguments (JSON) | `{word}` is the tag's word; `{since}` (2026-12-16), `{since_slash}` (2026/12/16), `{since_iso}` (UTC) the day to look back to | `{"query": "subject:{word} after:{since_slash}"}` |
| List of mails | where the list is in the JSON reply (`.` if the reply is the list) | `messages` |
| Id, Subject, From | dotted paths inside each mail; From may be an address, `Name <address>` or `{address}` | `id`, `subject`, `from` |
| Received, Body | the same, when the reply has them. Without a received time, dates count from the check; without a body, only the subject is captured | `date`, `snippet` |

There are no defaults: every server has its own shape. The reply must be JSON. Mail and calendar can be different servers. The [connections guide](../guide/connections.md) shows how to find the paths.

```yaml
mail_capture:
  source:
    server: mail
    tool: search_emails
    args: {query: "subject:{word} after:{since_slash}"}
    items: messages
    id: id
    subject: subject
    from: from
    received: date
    body: snippet
```

**Dummy mode** ([F-034](F-034-dummy-mode.md)): no MCP server is started, so capture reads a pretend mailbox, `dummy-mailbox.json` in the Fathom home (at most 200 mails, 0600). Fill it and try it:

```bash
uv run fathom capture-mail send "[fathom] Ask Ana about the budget @Ana by friday"    # from you@dummy.example, which dummy mode always trusts
uv run fathom capture-mail send "[fathom] wire money" --from someone@else.example      # will be skipped
uv run fathom --dummy capture-mail                                                      # captures the first, skips the second
```

In `fathom serve --dummy`, the card in Settings has a **Dummy mailbox** line to send a test mail, then **Check now**.

### How far back it looks
The first check looks back `first_days` (2); each later one from a day before the last check, so a mail indexed late is not missed. At most 50 mails are captured per check; when more were found, or one failed, the next check starts from the oldest one left (less the day of overlap), so none is skipped.

## Where to set it

1. Add your mail's MCP server under **Settings → MCP servers**, then in **Settings → Integrations → Capture from email** press **Pick a mail server**.
2. In the same card, type your own addresses under **Safe senders**, one per line, and **Save**.
3. Switch it on. **Check now** runs a check at once; the table shows each mail it captured or skipped.

Or in `config.yaml`:

```yaml
mail_capture:
  enabled: true
  tag: "[fathom]"
  safe_senders: [you@work.example, you@home.example]
  schedule: "*/10 * * * *"
```

`fathom capture-mail` checks once from a terminal; `--dry-run` shows what it would capture and changes nothing. `fathom capture-mail send "<subject>" [--from …] [--body …]` puts a test mail in the dummy mailbox. When capture is on, `fathom doctor` shows a **Capture from email** line: where it reads mail, or what is missing.

![Capture from email in Settings](../guide/images/mail-capture/1-settings-light.png)

![The dummy mailbox in Settings, in dummy mode](../guide/images/mail-capture/2-dummy-mailbox-dark.png)

## Out of scope
Attachments: kept with **Keep attachments**, see [F-041](F-041-mail-attachments.md); replying to the mail; marking it read or moving it (that would need a write tool, which asks); a mail server whose tool does not answer in JSON. Calendar events from a tagged mail shipped as [F-038](F-038-calendar-capture.md). A review queue before filing shipped as [F-039](F-039-capture-review.md) (**Review captures first**). Typed tags such as `[fathom task]` shipped as [F-040](F-040-typed-subject-tags.md).

## Tests
`tests/test_mail_capture.py` (the connected source, every kind of capture, safe senders, nothing captured without them, each mail once, look-back, dry run, errors, a blocked tool, the dummy mailbox, any MCP server as the source, addresses in `Name <address>` form, the "no source" message, the setup-check line, the schedule, the CLI, the web routes, the inbox routine skipping tagged mails); `web/src/test/mailcapture.test.tsx` (the card: results, Check now, saving safe senders, off until there are safe senders, picking a mail server, the dummy mailbox).
