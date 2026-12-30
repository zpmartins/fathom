# Documentation map

The docs are organised by **question**. Pick the one you have.

| Question | Read | Folder |
|---|---|---|
| *How do I install and use it?* | [User guide](guide/README.md) | `guide/` |
| *Which command does what?* | [Commands](guide/commands.md) | `guide/` |
| *Can I watch it first?* | [Demo videos](https://zpmartins.github.io/fathom/watch/), seven short ones | `videos/` |
| *How does it work, in pictures?* | [Fathom in pictures](guide/visual-tour.md) | `guide/` |
| *What does using it look like?* | [Tutorials](guide/tutorials/README.md), including [a working day](guide/tutorials/a-working-day.md) | `guide/tutorials/` |
| *Why does this product exist, and who is it for?* | [Vision](product/vision.md) | `product/` |
| *What do these words mean?* | [Glossary](product/glossary.md) | `product/` |
| *What is being built, and in what order?* | [Roadmap](product/roadmap.md) | `product/` |
| *What does feature X do, exactly?* | [Feature specs](features/README.md) (one file per feature) | `features/` |
| *How does it all fit together, as diagrams?* | [Functional map](architecture/functional-map.md) (features, screens, user flows) and [technical map](architecture/technical-map.md) (components, data flow, storage, agents, routines, CI) | `architecture/` |
| *How is it built?* | [Architecture overview](architecture/overview.md), then the topic pages | `architecture/` |
| *Why was it built this way?* | [Decision records](decisions/README.md) | `decisions/` |
| *How do I add a feature or an agent?* | [Adding a feature](process/adding-a-feature.md), [Adding an agent](process/adding-an-agent.md) | `process/` |
| *How do I check Fathom with a real model?* | [Live checks](process/live-checks.md): 13 checks on made-up data | `process/` |

## Reading order for newcomers

1. [Vision](product/vision.md), about 5 minutes
2. [Fathom in pictures](guide/visual-tour.md), about 10 minutes
3. [Architecture overview](architecture/overview.md), about 10 minutes
4. [Roadmap](product/roadmap.md), then whichever feature specs you care about

## How the documents relate

```mermaid
flowchart LR
  vision[Vision<br/>why] --> roadmap[Roadmap<br/>when]
  roadmap --> features[features/F-xxx<br/>what, per feature]
  features --> arch[architecture/*<br/>the how]
  features --> adr[decisions/ADR-xxxx<br/>why this way]
  adr --> arch
```
- **Vision** changes rarely. It holds the principles every feature must respect.
- **Roadmap** is the single list of features, each with its status and phase.
- **Feature specs** describe behaviour from the user's point of view, plus what the feature touches.
- **Architecture** pages describe shared parts used by many features: vault format, agent contract, configuration, approvals, security. Feature specs link to these pages instead of copying them.
- **Decision records (ADRs)** capture significant choices and the alternatives rejected. They are never edited after acceptance. When a decision changes, a new ADR supersedes the old one.

## Documentation rules

1. **One fact, one place.** Link to it; don't copy it.
2. A feature isn't done until its spec says `Status: Shipped`, and any architecture page it changed has been updated.
3. A choice that would be expensive to reverse gets an ADR.
