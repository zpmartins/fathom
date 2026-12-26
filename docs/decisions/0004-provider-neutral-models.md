# ADR-0004: Provider-neutral model profiles

- **Status:** Accepted
- **Date:** 2026-12-04

## Context
Different data and tasks may need different LLMs (cost, quality, privacy). Corporate gateways are often OpenAI-compatible.

## Decision
Named model profiles in config. Any LangChain provider, or `openai-compatible` (`base_url` + key), selected for each agent. The same applies to embeddings.

## Alternatives considered
A single fixed provider: simpler, but it blocks privacy-sensitive uses.

## Consequences
Prompts must not depend on one vendor's features. Test with at least two providers.

`orchestrator.model` is the default profile; an agent's `model:` overrides it for that agent. Both, and the profiles themselves, can be changed from Settings and the CLI ([configuration](../architecture/configuration.md#choosing-a-model-for-each-agent)).
