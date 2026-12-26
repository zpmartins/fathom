# F-040: Typed subject tags for email capture

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 4 (real use) |
| **Depends on** | F-037 (capture from email), F-018 (quick capture) |
| **Decisions** | None |

## Summary
Name the kind of capture in the tag itself: **`[fathom task]`**, **`[fathom idea]`**, **`[fathom note]`** or **`[fathom log]`** in a mail's subject makes a to-do, an idea, a note or a worklog line, so the text needs no `note:` or `idea:` in front. The plain `[fathom]` tag works as before.

## Why
On a phone, typing `[fathom] idea: ` is fiddly, and an autocorrected or forgotten prefix turns an idea into a to-do. A mail app can keep a few ready subjects (a signature, a text replacement, a template) such as `[fathom idea]`; the kind is then fixed before you type a word. It is parsing only: no model, no new tool.

## User stories
- As the owner, I want to mail `[fathom idea] a guild for the data people` from my phone so that it lands as an idea without a prefix.
- As the owner, I want `[fathom note]` with a long body to keep the body, as `note:` does today.
- As the owner, I want a mistyped tag such as `[fathom idee]` to show up as skipped with the reason, not to vanish or become a to-do.

## Behaviour

```mermaid
flowchart LR
  m["Subject from a safe sender"] --> t{"Which tag?"}
  t -- "[fathom] …" --> p["As typed (F-037):<br/>to-do, or note: idea: log:"]
  t -- "[fathom task] …" --> todo["To-do<br/>@owner, dates, priority read as usual"]
  t -- "[fathom note] …" --> note["Note<br/>+ the mail's text"]
  t -- "[fathom idea] …" --> idea["Note that starts Idea:<br/>+ the mail's text"]
  t -- "[fathom log] …" --> log["Worklog line"]
  t -- "[fathom other] …" --> skip["Skipped:<br/>unknown kind 'other'"]
```

| Subject | Becomes |
|---|---|
| `[fathom task] Ask Ana about the budget @Ana by friday` | a to-do, owner Ana, due Friday |
| `[fathom note] Ravi prefers invoices before the 5th` | a note; the mail's text is added after the subject |
| `[fathom idea] a guild for the data people` | a note that starts "Idea:"; the mail's text is added |
| `[fathom log] Reviewed the rollout for 45m` | a worklog line |
| `[fathom decision] Atlas moves to eu-west #initiative/atlas` | a line on the decision log ([F-046](F-046-decision-log.md)) |
| `[fathom idea]` with the text in the body | the body, as an idea |
| `[fathom urgent] call the bank` | skipped: "unknown kind 'urgent' in the tag" |

- **Words:** `task`, `idea`, `note`, `log`; `todo`, `to-do` and `worklog` also work. Any case, spaces around the word are fine (`[Fathom  Idea ]`).
- **The tag wins.** `[fathom task] note: send the minutes` is a to-do whose text is "note: send the minutes". A prefix that says the same kind again is dropped (`[fathom idea] idea: …` is not "Idea: idea: …").
- **The body:** kept for notes and ideas (as with `note:` today), ignored for to-dos and worklog lines, and used as the text when the subject is only the tag.
- **Your own tag:** the typed forms follow `mail_capture.tag`. The word goes just before its closing bracket, so `(me)` gives `(me idea)`. A tag with no closing bracket (`#fathom`) has no typed forms; use the prefixes.
- **The first tag in the subject counts**, plain or typed.
- **Unknown word:** a bracketed tag with another word, from a safe sender, is skipped with the reason and remembered, like any skipped mail, so a typo shows in Settings. From anyone else it is not a capture at all, as before: a colleague's `[Fathom Labs] release notes` is left to the inbox routine.
- **Searching the mailbox** is unchanged: the server is asked for the tag's word (`subject:fathom`), which finds the typed tags too.
- **The inbox routine** leaves mails with the plain tag or a known typed tag from a safe sender alone; a bracketed tag with an unknown word is an ordinary mail to it. An unknown bracketed tag never hides a real one later in the subject (`[Fathom Labs] FW: [fathom] call the bank` is a capture).

## Interfaces
| Interface | What the user does |
|---|---|
| Mail | `[fathom task]`, `[fathom idea]`, `[fathom note]`, `[fathom log]`, `[fathom decision]` in the subject |
| Web UI | Settings → Integrations → Capture from email lists the typed tags for the current tag, under the plain examples |
| CLI | `fathom capture-mail send "[fathom idea] a guild"` then `fathom --dummy capture-mail` |
| API | `GET /api/mail-capture` has `typed_tags` (`{task, idea, note, log}`, or `null` when the tag has no closing bracket) |

![Settings → Integrations → Capture from email, with the typed tags and a check's results in dummy mode](../guide/images/mail-capture/3-typed-tags-light.png)

## What it touches
- **Vault:** nothing new; captures land where F-037 puts them.
- **Agents:** none. No model reads the mail.
- **Configuration:** nothing new; the typed forms come from `mail_capture.tag`.
- **Approvals:** none.
- **Code:** `core/mail_capture.py` (`find_tag`, `typed_tags`, `capture_text`, the unknown-kind skip), `web/settings_api.py`, `web/src/screens/settings/MailCapture.tsx`.

## Acceptance criteria
- [x] Each typed tag makes its kind, in any case and with spaces around the word.
- [x] The plain tag and its prefixes behave exactly as before.
- [x] The typed tag wins over a prefix in the text; a repeated prefix of the same kind is dropped.
- [x] Notes and ideas keep the mail's text; a subject that is only a typed tag takes the body.
- [x] An unknown word is skipped with the reason; a stranger's mail is still skipped as a stranger.
- [x] Typed forms follow a changed tag; a tag with no closing bracket has none.
- [x] The inbox routine leaves typed-tag mails alone, and still handles a bracketed tag with an unknown word.
- [x] The Settings card shows the typed tags for the current tag.

## Tests
`tests/test_mail_capture.py` (typed forms of a tag, finding plain and typed tags, the first tag counting, the capture text for each kind, a whole check with each kind and an unknown word, a stranger's typed tag, a changed tag, the inbox routine, `typed_tags` in the web route); `web/src/test/mailcapture.test.tsx` (the card lists the typed tags, and hides them for a tag with no closing bracket).

## Out of scope
A `[fathom meeting]` tag that makes a calendar event (F-038); kinds of your own beyond the four.
