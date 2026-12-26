# F-039: Review queue for captures from email

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 4 (real use) |
| **Depends on** | F-037 (capture from email), F-040 (typed subject tags), F-018 (quick capture) |
| **Decisions** | None |

## Summary
An opt-in setting, **Review captures first**, next to the safe senders. With it on, a tagged mail from a safe sender is not filed straight into the inbox page: it waits in **Waiting for you** under **Captures from email**, showing what Fathom would file (to-do, note or worklog line, with its owner and due date). **Accept** files it, **Edit** lets you change the text first, **Reject** files nothing. Off by default: filing straight in stays the default.

## Why
A safe sender's address can be forged, and a phone's autocorrect can turn "call Ana by friday" into something else. Most of the time a mailed capture is fine as it is; sometimes the owner wants a look before anything lands in the vault.

## User stories
- As the owner, I want my mailed captures to wait for a quick yes so that nothing lands in the vault I did not mean.
- As the owner, I want to fix a mistyped capture before it is filed, not after.
- As the owner, I want to turn it off and have captures filed straight in, as before.

## Behaviour

```mermaid
flowchart LR
  m["Tagged mail<br/>from a safe sender"] --> r{"Review captures first?"}
  r -- "off (default)" --> f["Filed at once<br/>wiki/inbox.md, one commit"]
  r -- "on" --> q[("Waiting for you<br/>Captures from email<br/>capture_pending.json")]
  q -- "Accept" --> f
  q -- "Edit, then Accept edited" --> f
  q -- "Reject" --> x["Nothing filed"]
```

- **What waits** is the exact text Fathom would capture (with the typed tag's kind already applied, so `[fathom idea] …` waits as `idea: …`), the subject, the sender and when the mail arrived. The card shows the kind, owner and due date accepting would give.
- **Accept** files it exactly as capture from email does: the same inbox page, the same commit message, and dates such as "tomorrow" still count from when the mail arrived, not from when you accepted it.
- **Edit** opens the text; you can change the kind too (`note: …`, `log: …`). An empty text is refused.
- **Reject** files nothing. The mail is remembered as seen either way, so it never comes back.
- **Each mail once.** A mail that waits counts as seen; the next check does not queue it again.
- **Nothing expires.** A waiting capture is the owner's own note, so it stays until answered. Answered ones are kept 30 days for the record, then forgotten. At most 200 wait at once; past that a mail is left in the mailbox and tried again at the next check.
- **Busy vault.** If a turn holds the vault, Accept says so and the capture keeps waiting.
- **An accept that cannot be filed** (an edit to `log:` with nothing after it, a worklog date in the future) says why and the capture keeps waiting, with your edit, for another try.
- **A queue file that cannot be read** is never written over: the check marks new mails as failed (tried again later) and Waiting for you says what is wrong, until the file is fixed or moved aside.
- **Skipped mails are unchanged.** A mail from anyone else, or with an unknown typed tag, is skipped as before; only captures that would be filed wait.
- **No model**, as with F-037.
- The **Waiting for you** count in the top bar includes captures that wait.

## Interfaces
| Interface | What the user does |
|---|---|
| Web UI | Settings → Integrations → Capture from email → **Review captures first** (shows how many wait); **Waiting for you → Captures from email**: Accept, Edit, Reject. The results table marks queued mails *to review* |
| CLI | `fathom capture-mail` says how many wait; `fathom capture-mail review` lists them; `--accept ID [--text "…"]`, `--reject ID`; `--dry-run` says *would wait for review* |
| Config | `mail_capture.review: true` |
| API | `GET /api/capture/review`; `POST /api/capture/review/{id}` with `{"decision": "accept" \| "reject", "text"?: "…"}`; `GET /api/mail-capture` has `review` and `waiting`; a check's result has `queued` |
| Files | `<home>/capture_pending.json` (0600) |

![Settings → Capture from email with Review captures first on](../guide/images/mail-capture/4-review-setting-light.png)

![Waiting for you → Captures from email](../guide/images/mail-capture/5-review-queue-dark-nautical.png)

## Acceptance criteria
- [x] Off by default; with it off a capture is filed at once, as before.
- [x] On: a capture from a safe sender waits and nothing is written to the vault.
- [x] Accept files it with dates counted from when the mail arrived; Edit files the edited text; Reject files nothing.
- [x] A waiting mail is not queued again; a full queue leaves the mail for the next check.
- [x] A busy vault leaves the capture waiting.
- [x] Web, CLI and the dry run all show the queue.

## Out of scope
Reviewing captures typed in the Capture box (they are already the owner's own words); a per-sender choice (review some senders, not others); answering many at once.

## Tests
`tests/test_capture_review.py` (off by default, queued and nothing filed, each mail once, dry run, accept dated from the mail, edit and reject, worklog captures, a busy vault, an accept that cannot be filed, a full queue, a queue write error, tidying old answers, a broken queue file never written over, unknown keys, the CLI, the web routes and the setting); `web/src/test/capturereview.test.tsx` (list, accept, edit, reject); `web/src/test/mailcapture.test.tsx` (the setting and the count).
