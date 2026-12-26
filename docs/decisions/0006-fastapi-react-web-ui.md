# ADR-0006: FastAPI and React for the web UI

- **Status:** Accepted
- **Date:** 2026-12-04

## Context
The UI needs live agent activity, an interactive graph, markdown and YAML editors, and approval flows.

## Decision
FastAPI (shares `fathom.core`, streams with SSE) serving a React + TypeScript (Vite) single-page app. Cytoscape.js for the graph, CodeMirror for the editors.

## Alternatives considered
Streamlit or Gradio: fast to start, but weak for an interactive graph, streaming agent steps and editors. LangGraph's agent-chat-ui: chat only.

## Consequences
Two languages in the repo. The frontend is built and served by the Python server, so the user runs one command.
