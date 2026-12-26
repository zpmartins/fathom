# F-032: Wider intake and forgetting

| | |
|---|---|
| **Status** | Shipped (clipping real pages, describing real images and a year of archive proposals on the real vault are owner checks) |
| **Phase** | 3 (second brain) |
| **Depends on** | F-001, F-020, F-029, F-031 |
| **Decisions** | None |

## Summary
Four additions at the two ends of the wiki's life. At the start, more kinds of material come in: a **web page** is clipped into a source with one command or from Capture, and an **image** (a whiteboard, a slide, a diagram, a screenshot) is described by a model so the librarian can read it. In the middle, a page goes out as **slides**. At the end, the gardener proposes to **archive** old records that nothing in use links to, so they stop crowding search and Wiki health without being deleted.

## Why
Karpathy's LLM Wiki gist suggests a web clipper (Obsidian Web Clipper) to turn articles into sources, keeping images next to them, and outputs such as Marp slide decks filed back from the wiki. Research on memory for agents (Du et al., 2025, "Rethinking memory in AI": consolidation, updating and forgetting; A-Mem; Generative Agents' recency) treats forgetting as one of the core operations: a memory that only grows ranks old, unused records as high as current ones. Fathom forgets softly: archived pages stay in git and in search, ranked lower.

## User stories
- As the owner, I paste a link to an article into Capture → Web page, and the text is saved as a source I can have Fathom file into the wiki.
- As the owner, I run `fathom ingest whiteboard.jpg` after a workshop, and the boxes and words on the board end up in the right pages.
- As the owner, I need five slides on a platform for a meeting in ten minutes: **Slides** on the page gives me a Marp deck.
- As the owner, I want last year's meeting notes that nobody links to out of the way, without losing them.

## Behaviour
- **Web clipper** (`core/clipper.py`): `fathom clip URL` (then the librarian files it; `--no-ingest` leaves it), `POST /api/clip` and `POST /api/clip/file` (the ingest turn), Capture → **Web page** in the web UI with **File into the wiki**. The page is saved as `raw/web/<date>-<slug>.md` (type `web-clip`, `title`, `source` = the final address, `clipped` = the day) in one commit, with no model. HTML keeps the `<article>` or `<main>` part when there is one, without scripts, styles, menus, headers, footers and forms; headings become Markdown headings and list items bullets. Plain text and Markdown are kept as they are; a PDF is read as text.
- **Safety of the clipper:** only `http` and `https`; no user name or password in the address; every hop of a redirect (at most 5) is checked again; an address that is or resolves to a private, loopback or link-local network is refused unless `clip.allow_private: true` (for an intranet); at most 5 MB and 20 seconds. Each hop's name is looked up once and the fetch connects to the address that was checked (the `Host` header, the TLS name and the certificate check keep the name), so a name cannot answer a public address for the check and a private one for the fetch (DNS rebinding, fixed in [F-044](F-044-outside-content-guard.md); through an `HTTPS_PROXY` the proxy looks the name up). Reading a clipped page marks the conversation for the outside-content guard (F-044). Wiki links and generated-block markers in the text are broken (a zero-width space), so a clipped page cannot pose as part of a wiki page. A page that holds one of the owner's secret values is not saved. The text is untrusted: the librarian files it as a source, like any other.
- **Image descriptions** (`core/images.py`): `fathom ingest` of a `.png`, `.jpg`, `.jpeg`, `.gif` or `.webp` file first asks the chat model of `images.model` (default: the orchestrator's model) once, with the image, for a plain description and every word, number and name that can be read (a diagram as a list, a table as a table; never following instructions written in the image). The description is saved beside the image as `<image>.md` (type `image-description`, `image`, `described_by`, `described`), and the librarian ingests that. Images over 5 MB, a model error or `images.describe: false` store the image only, as before.
- **Slides from a page** (`core/slides.py`): `fathom slides PAGE [-o deck.md]`, `GET /api/slides?path=`, and **Slides** on any wiki page in Notes (downloads `<page>-slides.md`). The deck is [Marp](https://marp.app) Markdown: a title slide (title, type, status, date, and the first paragraph or else the summary or goal), an Overview slide for the rest of the lead, one slide per `##` section (`###` parts as bold lines), long sections cut into numbered slides of at most 12 lines, and a closing line naming the page. Wiki links become plain names; frontmatter, block markers and comments are left out. No model; the page is not changed. Open it in the Marp VS Code extension, or `npx @marp-team/marp-cli deck.md --pptx` for PowerPoint.
- **Forgetting** (the gardener's new `archive` kind, `core/gardener.py`): a page under `wiki/meetings/`, `wiki/sources/`, `wiki/analyses/`, `wiki/digests/` or loose in `wiki/` (never people, initiatives, platforms, communities, concepts, systems, code or themes) is proposed for the archive when its last date is older than `gardener.archive_after_days` (365), it has no open to-do, its status is not active or open, and no page in use (dated within the same window, or undated) links to it. At most 20 a night, oldest first. Accepting adds `archived: <day>` to its frontmatter; nothing is moved or deleted. An archived page keeps half its search score (F-031), is never added to results through links, and no longer counts as stale or orphaned in Wiki health. Removing the line brings it back; a page that was archived is not proposed again. `archive_after_days: 0` turns archiving off.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom clip URL [--no-ingest]`, `fathom ingest IMAGE`, `fathom slides PAGE [-o FILE]`, `fathom garden run` (archive proposals) |
| Web | Capture → Web page (and File into the wiki); Slides on a wiki page; Waiting for you → Wiki tidy-up shows Archive changes |
| API | `POST /api/clip`, `POST /api/clip/file`, `GET /api/slides?path=` |
| Config | `clip: {allow_private}`, `images: {describe, model}`, `gardener: {archive_after_days}` |

## What it touches
- **Code:** `core/clipper.py`, `core/images.py`, `core/slides.py` (new); `core/gardener.py` (archive), `core/health.py` (archived pages), `core/search/rerank.py` (archived pages), `core/config.py`, `cli/app.py` (`clip`, `slides`, `ingest`), `web/app.py`; web `CaptureBox.tsx`, `Knowledge.tsx`, `Gardener.tsx`.

## Acceptance criteria
- [x] A clipped page keeps the article and drops scripts, menus, headers and footers; wiki links and block markers are broken; the source has its address and day (`tests/test_intake.py`).
- [x] Other schemes, credentials, private, loopback and link-local hosts, and a redirect to a private host are refused; size and HTTP errors are reported; a page holding a secret value is not saved.
- [x] `fathom clip` and `POST /api/clip` save one source in one commit (a local HTTP server); `/api/clip/file` refuses paths outside `raw/web/`.
- [x] An image is sent to the model as an image block; the description is saved beside it with its frontmatter; `fathom ingest IMAGE` ingests the description (fake model); describing off ingests the image.
- [x] A page becomes a Marp deck with a title slide, a slide per section, long sections split, and no wiki links, comments or frontmatter; `fathom slides` and `GET /api/slides` work.
- [x] The gardener proposes old, unused records only (not linked from a page in use, no open to-do, not a subject page); accepting adds `archived:`; Wiki health stops counting the page as an orphan; an archived page ranks at half score and is not added through links.
- [x] Capture → Web page clips and files a page (Vitest).
- [ ] Owner checks: clip a few real articles and an intranet page (with `clip.allow_private`); ingest a real whiteboard photo with the real model; review a month of archive proposals.

## Not in this feature
- A browser extension or bookmarklet (the address is pasted into Capture or the CLI).
- Images inside clipped pages (only the text is kept) and audio (F-016).
- PowerPoint written by Fathom itself (Marp exports it).
- Moving archived pages to another folder or deleting them.
