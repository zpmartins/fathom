# F-041: Attachments from captured mails

| | |
|---|---|
| **Status** | Shipped (live check open) |
| **Phase** | 4 (real use) |
| **Depends on** | F-037 (capture from email), F-020 (received files), F-039 (review queue) |
| **Decisions** | None |

## Summary
When you mail yourself a capture with a file attached (a quote, a slide deck, a photo of a whiteboard), Fathom keeps the file in the vault as a received file and links it from the capture: `Review the quote 📎 [[2026-12-19-quote]]`. Off by default: Settings → Integrations → Capture from email → **Keep attachments** (`mail_capture.attachments: true`).

## Why
"Read this before Thursday" mails usually carry the thing to read. Until now only the subject and text were captured, and the file stayed in the mailbox, away from the to-do that points to it and out of reach of search.

## User stories
- As the owner, I forward a vendor quote to myself with `[fathom] Review the quote for the initiative Kelp`, and the to-do links the PDF, which is also listed under Kelp's **Files**.
- As the owner, I search for a figure from the quote and find the file's page.
- As the owner, with **Review captures first** on, I see the file names on the waiting capture and the files reach the vault only if I accept it.

## Behaviour

```mermaid
flowchart LR
  m["Tagged mail from a safe sender<br/>with files"] --> c{"Keep attachments?"}
  c -- off --> cap["Capture only (as before)"]
  c -- on --> l["List the mail's files<br/>(list-mail-attachments)"]
  l --> f["Keep: allowed type, up to the size limit,<br/>at most 5; skip pictures in the body"]
  f --> d["Download each<br/>(bytes never reach a model)"]
  d --> r{"Review captures first?"}
  r -- no --> v["raw/files/ + source page<br/>capture with 📎 links"]
  r -- yes --> h["Held in the Fathom home<br/>until you accept (kept) or reject (deleted)"]
```

1. **Which files.** Only mails that are captured (a safe sender, the tag) have their files looked at. A file is kept when its type is in `mail_capture.attachment_types` (default: pdf, docx, xlsx, pptx, csv, txt, md, json, png, jpg, jpeg, gif, eml; never programs or archives), it is no larger than `mail_capture.attachment_max_mb` (default 10, at most 25), and it is one of the first 5 such files of the mail. Pictures pasted into the mail's body (inline, such as a signature logo) are not files and are left out silently. Every other file left out says why in the check's results (*setup.exe not kept: exe file type is not allowed*).
2. **Kept as received files** ([F-020](F-020-received-files.md)): the file goes to `raw/files/<received day>-<name>.<ext>` and gets a source page in `wiki/sources/` (`via: email`, the sender, the text read from the file, quoted so it can never become a to-do or a link), committed as `fathom: attached quote.pdf (email)`. The same file twice is kept once.
3. **Linked from the capture.** The to-do, note, idea, decision or worklog line ends with ` 📎 [[<source page>]]` for each kept file. A capture that names an initiative, platform or community after a word saying its kind ("for the initiative Kelp", "in the guild Data") links the file there too, so it is listed in that page's Files block; otherwise only the capture links it.
4. **A file that cannot be fetched never stops the capture**: the capture is filed without it and the result says why (*quote.pdf not kept: mail: throttled*).
5. **With the review queue on** ([F-039](F-039-capture-review.md)) the files are downloaded when the mail is checked and held in `<home>/capture_files/<id>/`, outside the vault; the waiting capture lists them. **Accept** keeps them and links them as above; **Reject** deletes them.
6. **No model, no vendor code.** Fathom's own code calls the mail server's tools that the mail source names under `attachments:` in its `mail_capture:` entry (the tool that lists a mail's files), then the server's download tool (the **Received files** connection, the one `attach_file` uses). A listing tool set to Block in Settings → MCP servers is not called. Set the download tool to Block to keep agents from calling it, so that bytes go through Fathom's code and not a model; Fathom's own code calls it as `attach_file` does.
7. **Dummy mode**: `fathom capture-mail send "[fathom] Check the quote" --attach quote.pdf` puts a mail with the file (up to 2 MB) in the dummy mailbox.

## Interfaces
| Interface | What the user does |
|---|---|
| Web UI | Settings → Integrations → Capture from email → **Keep attachments**; the check's results say how many files were kept and why others were not; Waiting for you → Captures from email lists the held files |
| CLI | `fathom capture-mail` (results include the files); `fathom capture-mail send … --attach FILE` in dummy mode |
| Config | `mail_capture.attachments`, `attachment_max_mb`, `attachment_types`; for another mail server, `mail_capture.source.has_attachments` and `source.attachments` (see [configuration](../architecture/configuration.md)) |

## What it touches
- **Code:** new `core/mail_files.py`; `core/mail_capture.py` (reads the has-files flag or the listed files, one MCP hub per check opened only when a mail has files), `core/capture_review.py` (held files), `core/attachments.py` (`unlinked=True` keeps a file that names no page), `core/config.py` (`MailSourceCfg`).
- **Vault:** `raw/files/` and `wiki/sources/` as in F-020; the capture line carries 📎 links.
- **Home:** `capture_files/<id>/` while a capture with files waits for review.

## Acceptance criteria
- [x] A captured mail's allowed files are kept and linked from the capture; other files are listed with a reason (`tests/test_mail_files.py`).
- [x] A file is linked to the initiative the capture names.
- [x] Off by default; a mail without files, or a check with the setting off, calls no attachment tool.
- [x] A failed download still files the capture; a blocked listing tool is not called.
- [x] With review on, files wait outside the vault; accept keeps them, reject deletes them.
- [x] The Settings switch and the held files on a waiting capture (`mailcapture.test.tsx`, `capturereview.test.tsx`).
- [ ] Checked live against the owner's mail server (no live tests yet).

## Known limits
- Files shared as links (OneDrive, SharePoint) are not reached, as in F-020.
- The listing tool is called by Fathom's code even when it has no setting yet in Settings → MCP servers; set it to Block there to stop it.
- A to-do with files gets one 📎 link per file at its end; a long capture is cut to make room.
