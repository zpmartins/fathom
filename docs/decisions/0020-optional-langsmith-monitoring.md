# ADR-0020: Agent runs can be monitored in LangSmith, off unless the owner turns it on

- **Status:** Accepted
- **Date:** 2026-12-25

## Context
It should be possible to monitor the agents' interactions step by step, as an option, with LangSmith. LangSmith is the monitoring service of LangChain, which Fathom's agents already run on, and its client library is installed with it. Two rules pull the other way: Fathom keeps the owner's text on their computer unless they choose otherwise, and it names no outside work service ([ADR-0018](0018-platform-independent-connections.md)).

LangChain also has a switch of its own: with `LANGSMITH_TRACING=true` in the shell, perhaps set for another project, Fathom would have sent whole conversations, vault text and secrets included, with nothing on screen saying so.

## Decision
- **LangSmith is named**, as model providers are. ADR-0018 is about the owner's work tools (mail, chat, issues, wikis), which stay unnamed. No feature depends on LangSmith.
- **Off by default, on only through Fathom's setting** (`tracing:` in `config.yaml`). `core/__init__.py` turns LangChain's own switch off for the process, and `core/tracing.py` turns monitoring on around each model run when the setting says so.
- **The owner is told first** what is sent and where, on the screen and in the command.
- **One masking client** sends everything: known secrets are masked, and "steps only" sends a fixed list of fields with no text.
- **The address is a setting:** US, EU, or the owner's own server; `https` only, `http` for this computer.

## Alternatives considered
- **Document LangChain's environment variables:** no code, but no notice, no masking, and any shell could turn it on.
- **A generic exporter (OpenTelemetry):** names no service, but needs more packages and a collector to run, and shows agent runs less well. It can be added beside this later.
- **A trace viewer inside Fathom:** keeps everything local, but is much more to build.

## Consequences
- Anyone who relied on the environment variables with Fathom must now turn monitoring on in Settings.
- With text on, LangSmith (or whoever runs the server) holds vault and mail text, under the owner's account there.
- A new kind of model run must be wrapped in `traced(home)`, or it is not monitored. Forgetting it sends nothing, which is the safe side.
