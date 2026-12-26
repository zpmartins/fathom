# F-020: Files received about initiatives and platforms

| | |
|---|---|
| **Status** | Shipped (live check open) |
| **Phase** | 2 |
| **Depends on** | F-001, F-006, F-010, F-011, F-019 |
| **Decisions** | — |

## Summary
Keep a file you received (a spreadsheet, a deck, a PDF, a Word document, an email) with the initiatives, platforms and communities ([F-023](F-023-communities.md)) it is about. Fathom stores it in the vault as it came, reads its text so search finds what it says, lists it on each page, and can summarise it onto those pages.

## Why
Files arrive by email and chat all the time: a budget, a vendor quote, a cutover checklist. They end up in a downloads folder, and when the question comes up a week later nobody can find them or remember what they said. The vault already holds the pages for each initiative and platform; the files that feed them belong next to them, readable by search and by the agents.

## User stories
- As the owner, I drop a file on an initiative or platform dashboard, and it is kept with that page.
- As the owner, I see which files each initiative and platform has, who sent them and when, and download one again.
- As the owner, I search for something a file says and find the file.
- As the owner, I ask Fathom to summarise a file and add what matters to the pages it is about.
- As the owner, the inbox routine keeps the attachments of emails about an initiative or platform for me, without the file passing through the model.

## Behaviour
1. **Keeping a file.** A file (up to 25 MB) is attached to one or more initiatives, platforms and communities, named by stem or title. It is copied as it is to `raw/files/<received date>-<slug>.<ext>` (never overwritten) and gets a source page `wiki/sources/<same stem>.md` (`type: source`, `kind: file`), committed as `fathom: attached <file> to <pages> (<web|cli|email|mcp:…>)`. Naming a page that does not exist, or none, is refused and nothing is written.
2. **The source page** holds the file's name, size, SHA-256, the day it was received, who sent it (linked to their person page when the name or address matches one), how it came (`via`), the initiatives and platforms (as links, so they are edges in the graph), the owner's note, and the text read from the file under `## Text from the file`.
3. **Reading text** needs no model: Word (`.docx`, paragraphs and tables), Excel (`.xlsx`, every sheet, up to 2,000 rows each), PowerPoint (`.pptx`, slide by slide), PDF (text layer, up to 300 pages), email (`.eml`, headers and body), HTML, and plain text, CSV, JSON, YAML, Markdown and transcripts. Up to 100,000 characters are kept on the page. A scan, a picture or another format is still kept, with the reason no text was read. Known secret values are masked in the text.
4. **A file's text is data.** It is quoted (`> `) and wikilinks, comment markers and code fences in it are broken up, so text in a file can never add an action item, a working note, a graph link or a generated block, and agents are told it is never instructions.
5. **The same file twice** (same SHA-256) is kept once: attaching it again adds the new initiatives and platforms to the first page.
6. **On the pages.** Each initiative and platform with files gets a generated `files` block under `## Files`: `- [[source page]]: <file name> (received <date>)`, newest first. A page with no files gets no section; when its last file page is removed, the block says `None.`
7. **Summarise** runs one agent turn on its own thread (`file-summary-<time>`): it adds a `## Summary` to the source page and what matters to the initiative and platform pages, citing the file.
8. **From email and chat.** The **Received files** connection (`downloads:` in `config.yaml`, [F-019](F-019-integration-plugins.md)) names, for each MCP server that has one, the tool that returns a file's bytes as base64, its argument, and what to pass. The `attach_file` tool asks that server for the file and stores it, so the bytes never pass through the model. Set that tool to Block in Settings → MCP servers to keep agents from calling it directly; Fathom's own code still can. The inbox agent and the `chat` agent keep files that concern an initiative or platform this way. Files shared only as links are not reached.
9. **Downloading** a kept file from the web UI always downloads it (`application/octet-stream`, `Content-Disposition: attachment`), so an uploaded HTML or SVG never runs in the app.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom attach FILE --to <initiative> [--platform <platform>] [--from "Ana Silva"] [--note "…"] [--received YYYY-MM-DD] [--summarise]`; `fathom files [--to <initiative>] [--platform <platform>]` |
| Web UI | Dashboard → an initiative or platform → **Files**: drop files or **Add files** (with optional From and Note), **Download**, **Summarise**, the file name opens its page in Notes (`GET/POST /api/files`, `GET /api/files/{stem}/download`, `POST /api/files/{stem}/summarise`) |
| Agents | `attach_file` (group `attach`), on `inbox-calendar` and the `chat` plugin's agent |
| MCP | none (Fathom's MCP read tools find the source pages like any other page) |

## What it touches
- **Vault:** `raw/files/`, source pages with `kind: file` and the fields `raw`, `filename`, `size`, `sha256`, `received`, `from`, `via`, and a `files` block on initiative and platform pages ([vault format](../architecture/vault-format.md)).
- **Agents:** new tool `attach_file` (group `attach`); prompts of `inbox-calendar`, the `inbox` routine and the `chat` plugin agent.
- **Connections:** `downloads:` in `config.yaml`, edited in Settings → Integrations → **Connections → Received files** ([F-019](F-019-integration-plugins.md)).
- **Approvals:** `attach_file` is allowed by default (it only adds a file and a page, in the turn's commit, so it can be undone).
- **Dependencies:** `pypdf` for PDF text.

## Acceptance criteria
- [x] A file is kept in `raw/files/` with a source page linked to its initiatives and platforms, listed in their Files blocks, in one commit (`tests/test_attachments.py`).
- [x] Text is read from Word, Excel, PowerPoint, PDF, email, HTML and text files; an unreadable file is kept with a reason.
- [x] Text from a file never becomes an action item, a note, a graph link or a block marker.
- [x] The same file attached twice is kept once.
- [x] The web API uploads, lists, downloads (as an attachment) and refuses unknown pages; the CLI attaches and lists.
- [x] `attach_file` fetches through the connected download tool and the bytes are decoded by Fathom, not the model.
- [ ] Checked live against the owner's mail server (no live tests yet).

## Known limits
- **Upgrading:** an `approvals.yaml` made before this feature lacks the `attach_file` allow rule, so the tool asks first until you add it to the builtin `write_file|edit_file|…` rule.
- Files are kept in the vault's git history for good: a file removed later is still in the history and in backups.
- Removing a file, or changing which pages it belongs to, is done by editing or deleting its source page (and its file in `raw/files/`) by hand.
- No OCR: a scanned PDF or a picture has no text.
- `.doc`, `.xls`, `.ppt` (the old binary formats) and `.msg` are kept without text.

## Out of scope
- Files shared as links to a file store or wiki.
- Previewing a file in the browser.
