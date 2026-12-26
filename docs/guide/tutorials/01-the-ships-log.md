# 1. The ship's log

*In which Captain Marina finds out why the ferry served 300 fish pies to 12 passengers.*

**You learn:** `fathom ingest`, `fathom ask`, `fathom search` and `fathom chat`.

## The story

On Monday morning the bosun, Rui Alves, sends Marina his weekly log as a plain text file. It's long, a bit salty, and full of things she will need again: who promised what, which platform broke, and why the Galley app ordered 300 fish pies for the 07:15 crossing.

Marina won't read it twice. She'll feed it to Fathom once and ask questions whenever she likes.

## Step 1: feed the log to Fathom

```bash
fathom ingest ~/Downloads/bosuns-log-week-49.md
```

The file is copied into `raw/docs/`, where it can never be changed. The **librarian** agent then reads it and writes the wiki pages. You see the agent's reply, then maybe a warning or two:

```
Filed the bosun's log for week 49:
- [[bosuns-log-week-49]] (source summary)
- updated [[galley]]: the quantity field accepted "300" when "30" was meant
- updated [[rui-alves]], [[barnaby-hake]]
- new concept [[high-tide-flooding]]
! people: "Barnaby" and "B. Hake" may be the same person (fathom people merge)
```

The line starting with `!` is a warning, not an error. Fathom noticed what looks like the same person written two ways. Merge them:

```bash
fathom people merge "Barnaby Hake" "B. Hake"
```

## Step 2: ask a question

```bash
fathom ask "Why did Galley order 300 fish pies on Tuesday?"
```

```
The quantity field in the Galley app accepted "300" when the cook typed "30",
and nobody confirmed the order [[bosuns-log-week-49]]. Barnaby Hake noticed at
06:50 and the extra pies were given to the harbour seals [[galley]].
```

Every claim cites its page with a `[[link]]`, so you can always check where an answer came from.

## Step 3: search when you don't know the words

```bash
fathom search "flooding"
fathom search "pies" --platform galley --since 2026-12-01
```

Search matches on meaning as well as words, so "flooding" also finds the page about "water in the server room". If the embedding model is offline, the first line says `(keyword search: ...)` and you still get results.

## Step 4: keep a good answer

In `fathom chat`, ask your question, then keep the answer:

```
> Summarise everything that went wrong on the Galley app this month.
... (answer) ...
> Save this as an analysis.
Filed as [[galley-incidents-december]] under wiki/analyses/.
```

Next month, that analysis is a page like any other: searchable, linked and in git. Type `/exit` to leave chat.

## Behind the scenes

```mermaid
sequenceDiagram
  actor Marina
  participant Raw as raw/docs
  participant Lib as Librarian
  participant Wiki as wiki/
  participant Git as git
  Marina->>Raw: fathom ingest bosuns-log-week-49.md
  Raw->>Lib: new source
  Lib->>Wiki: source summary + galley, people, concept pages
  Wiki->>Git: one commit: "ingest bosuns-log-week-49"
  Marina->>Wiki: fathom ask "...fish pies?"
  Wiki-->>Marina: answer with [[links]]
```

## Try it yourself

1. Ingest any meeting notes or report you have.
2. Ask one question you know the answer to, and check that its citations are right.
3. Run `fathom lint` to see the health check of your wiki: orphan pages, broken links and duplicates.

Next: [the galley meeting](02-the-galley-meeting.md).
