# 2. The galley meeting

*In which a meeting about soup produces three decisions, two tasks and one argument about croutons, and Marina writes only one-liners.*

**You learn:** `fathom meeting start`, the markers, `/end`, `fathom meeting review`, and how tasks are born.

## The story

The Galley app needs a fix before the Christmas sailings. Marina meets Barnaby Hake (cook and owner of Galley) and Isla Mareta (navigator, who wrote the order screen "in a storm, on a Friday").

Marina wants to listen, not take minutes, so she types short lines and lets Fathom do the rest.

## Step 1: start the capture

```bash
fathom meeting start "Galley fix before Christmas" --attendee "Barnaby Hake" --attendee "Isla Mareta"
```

If the meeting is in your calendar, start it from the event instead, and the title and attendees fill in by themselves:

```bash
fathom prep evt-4711                          # a brief to read before you go in
fathom meeting start --event evt-4711
```

## Step 2: type while people talk

Each line is saved **at once**, with the time. No AI runs while you type, so nothing slows you down. Use the markers when you can:

| Marker | Means | Example |
|---|---|---|
| `!` | a decision | `! max order is 50 per crossing` |
| `?` | an open question | `? who approves orders over 50` |
| `>` | an action | `> Isla adds a confirm screen by Fri` |
| `@name` | who said it | `@Barnaby croutons are not optional` |

What Marina types:

```
quantity field takes anything, even 3000
@Barnaby the seals were very happy though
! max order is 50 per crossing
> Isla adds "are you sure?" screen by Friday
? who approves orders over 50
@Isla croutons should be a separate item
@Barnaby croutons are NOT optional
> order test pies for the trial run
/end
```

`/end` seals the capture. If you get pulled away, type `/quit` instead and come back later with `fathom meeting resume`.

## Step 3: turn it into notes

```bash
fathom meeting list
fathom meeting review 2026-12-08-galley-fix-before-christmas
```

The **meetings** agent drafts the page, then asks only about what is missing:

```
? "order test pies for the trial run": who owns it, and by when?
(empty to skip) > Barnaby, next Wednesday
? "who approves orders over 50": is that answered anywhere?
(empty to skip) > Rui approves them
? "quantity field takes anything, even 3000": who said it? (I guessed Isla)
(empty to skip) > me
```

You can skip any question, or answer "unknown". The rest are marked unconfirmed, and you can come back to them later.

## Step 4: what you get

A meeting page in `wiki/meetings/`, with:

- **Summary**, **Decisions** and **Discussion by topic**, for example *"[[Barnaby Hake]]: croutons are not optional"*
- **Action items**, as task lines:

  ```
  - [ ] Add "are you sure?" screen for large orders 👤 [[Isla Mareta]] 📅 2026-12-12 #platform/galley ^a-c0p1
  - [ ] Order test pies for the trial run 👤 [[Barnaby Hake]] 📅 2026-12-17 #platform/galley ^a-p1e5
  ```
- **Open questions** and **My notes**. My notes holds your one-liners, word for word.

The people pages and the Galley platform page link back to the meeting, and the tasks show up at once:

```bash
fathom actions --platform galley
```

When Isla ships the screen, tick her task off:

```bash
fathom actions done c0p1
```

## Behind the scenes

```mermaid
stateDiagram-v2
  [*] --> Capturing: meeting start
  Capturing --> Sealed: /end
  Capturing --> Paused: /quit
  Paused --> Capturing: meeting resume
  Sealed --> Draft: meeting review
  Draft --> Asking: 3 gaps found
  Asking --> Draft: Marina answers
  Draft --> Compiled: no gaps left
  Compiled --> [*]: meeting page + 2 tasks + people updated
```

## Try it yourself

Capture your next real meeting with nothing but one-liners and markers. Afterwards, count how many questions the review asks you. Next time, use more `@name` and `>` markers, and watch the count drop.

Next: [charting the fleet](03-charting-the-fleet.md).
