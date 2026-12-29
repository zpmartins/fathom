# F-017: Import an existing notes archive

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 2 |
| **Depends on** | F-001, F-011 |
| **Decisions** | — |

## Summary
Bring years of notes from Obsidian, Notion or any folder of Markdown or text files into Fathom in one step, then have the librarian turn them into wiki pages a note at a time.

## Why
A new knowledge base starts empty; most owners already have notes elsewhere. Copying them by hand, or ingesting them one `fathom ingest` at a time, is too slow to happen. Serves the vision's "your knowledge, in files you own" principle: the notes are kept as they came, in git, and the wiki is compiled from them.

## User stories
- As the owner, I want to see what an archive would bring in before anything changes, so that I don't fill the vault with junk.
- As the owner, I want the import to be one commit, so that I can undo it in one step.
- As the owner, when I import the same folder or file again, I want to choose between merging, duplicating and replacing, so that I don't end up with a second copy of every note by accident.
- As the owner, I want the librarian to work through the notes in small runs that I can stop and pick up again, so that cost and review stay under my control.

## Behaviour
1. **Plan.** Fathom reads a folder or a `.zip` and lists the notes (`.md`, `.markdown`, `.txt`) and attachments (images, PDF, CSV, Office files, `.vtt`) it would copy, and what it leaves out and why. Nothing changes.
   - The style is detected: an **Obsidian** vault (it has `.obsidian/`), a **Notion** export (at least half the pages, or the folders they sit in, end in a 32-character id, which is removed from file and folder names), or plain **Markdown**.
   - A zip that holds a single folder is imported without that folder in the paths.
   - Hidden files and folders, `.obsidian/`, `.trash/`, `.git/`, `node_modules/` and `__MACOSX/` are skipped.
   - Symlinks are never followed (listed as left out). A zip entry with an absolute path, a drive letter or `..` makes the whole zip refused.
   - A note or text attachment (`.csv`, `.vtt`, `.svg`) that holds the value of one of your secrets is left out (named, never shown). An encrypted zip entry is left out; one that cannot be read (damaged, or an unsupported compression) stops the import with a clear message.
   - Limits: 20 MB per file, 500 MB per import, 20,000 files.
   - `.txt` and `.markdown` become `.md`; names that differ only in case get `-2`, `-3`.
2. **Import.** The files are copied as they are into `raw/imports/<name>/` and committed as `import: N notes from <name> (<style>)`, after the owner's own edits are committed. If anything fails, the folder is removed and nothing is committed. The notes are searchable straight away (raw sources are indexed).
3. **Import again.** When the archive was imported before, Fathom says so and asks what to do; nothing is copied until you choose. It counts as imported before when an earlier import has the same name (ignoring case, punctuation and the ` (1)` a browser adds to a second download), or when at least half of its notes are in an earlier import, unchanged and at the same path (a renamed folder, a new export). If several earlier imports fit, the newest with the same name is offered and you can pick another.

   | | Merge | Duplicate | Replace |
   |---|---|---|---|
   | Where it goes | the earlier import's folder | a folder of its own, `<name>-2` | the earlier import's folder |
   | New in the archive | added | everything is copied | added |
   | Changed in the archive | updated | | updated |
   | Gone from the archive | kept | | removed |
   | You edited it in the vault, unchanged in the archive | yours is kept | | the archive's version |
   | You and the archive both changed it | yours is kept, the archive's is added beside it as `<name> (imported <date>).md` | | the archive's version |
   | You deleted it from the vault, unchanged in the archive | stays deleted | | comes back |
   | You added it to the folder yourself | kept | | kept |

   - Before you choose you see what merging and replacing would do, in numbers, and for a replace which files go.
   - A merge or replace is one commit (`import: N notes from <name> merged into <folder>`, `import: N notes from <name>, replacing <folder>`), after your own edits are committed, so the old versions stay in git's history and History can undo it. If anything fails, every file is put back. With nothing to change, there is no commit.
   - Only new and changed notes are ingested again. A changed note gets a new conversation that asks the librarian to update the pages already made from it. Wiki pages made from a removed note stay; the librarian's `lint` and you decide about those.
   - An undone merge counts as your own edit: merging the same archive again leaves it undone. Choose Replace to bring it back.
4. **Ingest.** The librarian ingests one note per conversation (`ingest /vault/raw/imports/...`), oldest import first, following the `ingest` skill: a source page, updates to every page the note touches, index and log. Which notes are done is kept in `<Fathom home>/imports.json`.
   - Each note is claimed when its turn starts, so two runs at once (the CLI and the web UI, two tabs) never take the same note.
   - A note is done once its turn runs to the end, wherever it runs. One that stops for an approval or a question waits for the answer (under Waiting for you in the web UI, or in `fathom chat`) and the next note goes ahead; the answer that finishes its turn marks it done. Each note has its own fixed conversation, so a note is always picked up where it stopped. A turn that fails or is stopped releases the note, to be tried again; an unanswered note is offered again after six hours.
   - A note the owner deleted from the vault is no longer counted.

## Interfaces
| Interface | What the user does |
|---|---|
| CLI | `fathom import notes PATH [--dry-run] [--again merge\|duplicate\|replace] [--into NAME]` (asks about a repeat when `--again` is left out; with nobody to answer it stops and changes nothing), `fathom import status`, `fathom import continue [--limit 5] [--batch NAME]` |
| Web UI | Settings → Import notes: choose a `.zip`, review what would be imported and what is left out, choose **Merge**, **Duplicate** or **Replace** if it was imported before, **Import**, then **Ingest next note** per import with its progress |
| MCP | none |

## What it touches
- **Vault:** `raw/imports/<name>/` (a fourth way into `raw/`, see [vault format](../architecture/vault-format.md)).
- **Fathom home:** `imports.json` (ingest progress, and a hash of each file as the archive last had it), `uploads/` (a web upload until it is imported or discarded; removed by the next upload once a day old).
- **Agents:** none new; the librarian's `ingest` skill.
- **Configuration:** none.
- **Approvals:** none new; the ingest turns go through the usual rules.
- **Web API:** `POST /api/imports/upload?name=` (the `.zip` as the request body), `DELETE /api/imports/upload/{id}`, `POST /api/imports` (`mode` and `into` for a repeat; 409 when a repeat has no `mode`), `GET /api/imports`, `POST /api/imports/next`.

## Acceptance criteria
- [x] A dry run lists notes, attachments and what is left out, and changes nothing.
- [x] Obsidian, Notion and plain Markdown are detected; Notion ids are removed from names.
- [x] Unsafe zip paths are refused; symlinks are not followed; notes holding a secret value are left out.
- [x] An import is one commit under `raw/imports/<name>/`; a duplicate gets its own folder.
- [x] An archive imported before is never copied without a choice, in the web UI, the CLI and the API; merge removes nothing and keeps the owner's edits, replace leaves what the archive has, and either is one commit that a failure rolls back.
- [x] `fathom import continue` ingests notes one turn each and records progress; a stopped note is tried again.
- [x] A note that stops at a question is marked done when the answer finishes its turn, from any front end; the next note goes ahead meanwhile, and no note is handed out twice.

## Out of scope
- Converting Notion databases (CSV) into wiki pages beyond what the librarian makes of them.
- Rewriting Obsidian `[[links]]` or embeds inside the imported files (they are kept as they came).
- Combining the text of a note that you and the archive both changed (both versions are kept).
- Asking about a repeat in `fathom ingest`, which adds one document at a time.
- Uploading a folder from the browser (zip it first, or use the CLI).

## Open questions
- Should ingest runs be schedulable (a routine that ingests N notes a night)?
