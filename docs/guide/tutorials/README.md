# Tutorials: life aboard the *Harbourline*

These tutorials show Fathom **in use**, not how to install it. For installing, see [getting started](../getting-started.md).

Every tutorial follows the same crew, at a ferry company called **Harbourline Ferries**. Each one is a short story with a problem, the commands that solve it, and what you see. A diagram then shows what happened behind the scenes.

Commands are shown as `fathom ...`. Type `uv run fathom ...` if you installed with uv. If you use the Docker alias from getting started, plain `fathom ...` works as shown. Outputs are shortened examples: your text will differ, but the shape is the same.

Would you rather watch? The [demo videos](https://zpmartins.github.io/fathom/watch/) show the app in seven short films.

## Meet the crew

```mermaid
flowchart TB
  marina([Captain Marina Costa<br/>Head of Platforms, you])
  subgraph crew[The crew]
    ana[Ana Silva<br/>Quartermaster<br/>lead of Anchor]
    rui[Rui Alves<br/>Bosun<br/>runs operations]
    barnaby[Barnaby Hake<br/>Ship's cook<br/>owner of Galley]
    isla[Isla Mareta<br/>Navigator<br/>architect of Compass]
  end
  subgraph fleet[The fleet: platforms]
    anchor[Anchor<br/>tickets and billing]
    galley[Galley<br/>onboard food ordering]
    compass[Compass<br/>route planning API]
    foghorn[Foghorn<br/>passenger announcements]
    lighthouse[Lighthouse<br/>monitoring]
  end
  subgraph voyages[The voyages: initiatives]
    dry[Operation Dry Socks<br/>get the servers out of the<br/>basement that floods at high tide]
    parrot[Parrot Protocol<br/>announcements in 5 languages]
  end
  subgraph guilds[The guilds: communities]
    knot[The Knot Guild<br/>on-call, every other Wednesday]
  end
  kraken[Kraken Supplies Ltd<br/>a vendor who loves cc]
  marina --- crew
  ana --- anchor
  barnaby --- galley
  isla --- compass
  dry --> anchor & galley & compass
  parrot --> foghorn
  rui --- knot
  kraken -. emails .-> marina
```

## The tutorials

| # | Tutorial | You learn | Time |
|---|---|---|---|
| 1 | [The ship's log](01-the-ships-log.md) | ingest a document, ask questions, search | 10 min |
| 2 | [The galley meeting](02-the-galley-meeting.md) | capture a meeting live and turn it into notes and tasks | 15 min |
| 3 | [Charting the fleet](03-charting-the-fleet.md) | initiatives, platforms, teams, tasks, status and the graph | 20 min |
| 4 | [Message in a bottle](04-message-in-a-bottle.md) | the inbox that learns from your answers, and ignores pirates | 15 min |
| 5 | [The harbour master's portal](05-the-harbour-masters-portal.md) | connect a corporate API and a web portal, with limits | 15 min |
| 6 | [Ship's bells](06-ships-bells.md) | routines, your own routine, and the scheduler | 10 min |
| 7 | [Who holds the wheel](07-who-holds-the-wheel.md) | the approval policy: allow, ask, deny, comments and undo | 15 min |
| 8 | [The Knot Guild](08-the-knot-guild.md) | communities (guilds): a page for a regular gathering, its meetings, tasks and prep | 10 min |
| ⚓ | [A working day aboard](a-working-day.md) | one full day that uses every feature | 20 min |

You can read them in any order. Read 3 before 4 if you can, because the inbox files email onto the pages built in 3.

## What each tutorial covers

```mermaid
flowchart LR
  t1[1 Ship's log] --> ingest[ingest, ask, search]
  t2[2 Galley meeting] --> meet[meeting capture, review, tasks]
  t3[3 Charting] --> status[initiatives, platforms,<br/>people, actions, graph, lint]
  t4[4 Bottle] --> inbox[inbox, notes, attention]
  t5[5 Harbour master] --> sys[systems, http_request, web]
  t6[6 Bells] --> rt[routines, serve, Docker]
  t7[7 Wheel] --> ap[approvals, comments, git undo]
  t8[8 Knot Guild] --> guild[communities, guild meetings, prep]
  day[⚓ A working day] --> ingest & meet & status & inbox & sys & rt & ap & guild
```
