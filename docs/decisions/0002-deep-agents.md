# ADR-0002: Use LangChain Deep Agents for the agent system

- **Status:** Accepted
- **Date:** 2026-12-04

## Context
The owner wants many specialised agents, and expects to add more over time. The agents do a lot of reading and writing of files.

## Decision
Use `deepagents`: a main orchestrator plus subagents defined as data, with built-in file tools on a real-folder backend, skills, memory and interrupts.

## Alternatives considered
A. A LangGraph supervisor with hand-built specialist agents: the most control, but the most code. B. Independent scripts: simplest, but no questions that span several areas.

## Consequences
New agents can be added as folders. The framework is young, so pin versions and keep a thin adapter (the agent registry) between our agent contract and the framework.
