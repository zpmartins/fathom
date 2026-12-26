# Decision records (ADRs)

Each ADR is a short record of **one significant decision**: one that would be expensive to reverse, or that someone would later ask "why?" about. An accepted ADR is never edited. If a decision changes, write a new ADR and mark the old one as `Superseded by ADR-XXXX`.

Use [`_template.md`](_template.md) and the next free number.

| ADR | Decision | Status |
|---|---|---|
| [ADR-0001](0001-llm-wiki-pattern.md) | Use the LLM Wiki pattern (compiled knowledge) instead of plain retrieval (RAG) | Accepted |
| [ADR-0002](0002-deep-agents.md) | Use LangChain Deep Agents for the agent system | Accepted |
| [ADR-0003](0003-markdown-git-source-of-truth.md) | Markdown files under git are the source of truth | Accepted |
| [ADR-0004](0004-provider-neutral-models.md) | Provider-neutral model profiles | Accepted |
| [ADR-0005](0005-lancedb.md) | LanceDB as the embedded vector store | Superseded by ADR-0010 |
| [ADR-0006](0006-fastapi-react-web-ui.md) | FastAPI and React for the web UI | Accepted |
| [ADR-0007](0007-approval-policy-fail-closed.md) | One owner-defined approval policy; unknown tools need approval | Accepted |
| [ADR-0008](0008-meeting-capture-typed-plus-transcript.md) | Meeting capture: typed comments plus an optional transcript | Accepted |
| [ADR-0009](0009-mcp-server-exposure-groups.md) | Expose Fathom over MCP in tool groups, read-only by default | Accepted |
| [ADR-0010](0010-sqlite-vector-store.md) | SQLite with sqlite-vec as the embedded vector store | Accepted |
| [ADR-0011](0011-typed-status-pages.md) | Status pages are typed kinds on one engine (initiatives and platforms) | Accepted |
| [ADR-0012](0012-docker-deployment.md) | Docker deployment with external mounts | Accepted |
| [ADR-0013](0013-web-ui-inside-serve.md) | The web UI runs inside `fathom serve` | Accepted |
| [ADR-0014](0014-integrations-as-plugins.md) | Integrations are plugins over MCP, never core code | Accepted, amended by ADR-0018 |
| [ADR-0015](0015-ui-naming-styles.md) | The web UI's names are a choice; the vault's names are fixed | Accepted |
| [ADR-0016](0016-mcp-tool-settings-and-human-only-settings.md) | One owner setting per MCP tool; only the owner changes settings | Accepted |
| [ADR-0017](0017-local-only-web-server.md) | The web server answers only the computer Fathom runs on | Accepted |
| [ADR-0018](0018-platform-independent-connections.md) | Fathom names no outside service; connections say which MCP server does which job | Accepted |
| [ADR-0019](0019-naming-styles-are-data-files.md) | Naming styles are data files, not plugins | Accepted |
| [ADR-0020](0020-optional-langsmith-monitoring.md) | Agent runs can be monitored in LangSmith, off unless the owner turns it on | Accepted |
