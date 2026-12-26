"""Fathom as an MCP server (F-012): the ``read``, ``capture`` and ``write`` groups.

Other tools (Claude Desktop, Claude Code, IDEs, other agents) reach the
knowledge base through the official MCP SDK (MCPServer), over stdio
(``fathom mcp``) or streamable HTTP at ``/mcp`` inside ``fathom serve``
(bearer token from ``fathom mcp token``).

Every call goes through the approval policy with ``source: fathom-mcp`` and
the client's name as the agent (``mcp-client:<name>``), and is written to the
audit log. Read tools only read ``wiki/`` (never ``raw/``, never through a
symlink out of it) and never write; a search query goes to the configured
embedding model, as ``fathom search`` does. Every result has every known
secret value masked. The client's name is what the client says it is.

The ``capture`` group has one tool, ``capture``, that adds a to-do or a note
to the inbox page (``wiki/inbox.md``), or a line to the worklog's day page
(``wiki/worklog/<day>.md``), and commits it, as the web UI's quick capture does.

The ``write`` group (F-028) files a decision on a subject page, saves a raw
source or ticks a task (``core/mcp_write.py``). When the policy asks about a
write, the call waits in a queue for the owner (``pending_approval``) and the
client reads the outcome with ``approval_status``. A read call the policy
would ask about is refused with the rule to add.

The ``agents`` group lets a client ask the main assistant or an agent the
owner offers (``mcp_expose: true``), and run a routine
(``core/mcp_agents.py``). Each is a model turn on the session ``fathom serve``
holds (``turner``); over stdio there is none, and these tools say how to
connect over HTTP. The prompts ``daily-brief``, ``meeting-prep`` and
``initiative-review`` come with the ``read`` group.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anyio
from mcp.server.context import ServerRequestContext
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations

from fathom import __version__
from fathom.core import mcp_agents
from fathom.core.config import FathomConfig, load_config
from fathom.core.contacts import load_contacts
from fathom.core.mcp_write import (
    EXPIRE_DAYS,
    WRITE_TOOLS,
    WriteError,
    enqueue,
    run_write,
    status_text,
)
from fathom.core.mcp_write import get as queued_call
from fathom.core.notes import resolve_page, wiki_pages
from fathom.core.policy import PolicyStore, ToolCall
from fathom.core.redaction import mask_snippet, redactor_for, secret_values
from fathom.core.search.indexer import SearchResult, open_indexer
from fathom.core.search.rerank import rank_cfg, ranked_keyword_search
from fathom.core.secrets import Secrets
from fathom.core.status_pages import (
    COMMUNITY,
    INITIATIVE,
    PLATFORM,
    PageKind,
    dashboard_data,
    load_portfolio,
    portfolio_rows,
    status_check,
)
from fathom.core.text import fold, split_page
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault

SOURCE = "fathom-mcp"
GROUPS = ("read", "capture", "write", "agents")
BUILT_GROUPS = ("read", "capture", "write", "agents")
READ_TOOLS = (
    "search_knowledge",
    "read_page",
    "list_pages",
    "related_pages",
    "graph_neighbors",
    "initiative_status",
    "platform_status",
    "community_status",
    "list_actions",
    "get_person",
    "recent_activity",
)
MAX_PAGE_CHARS = 60_000
_LIST_LIMIT = 500
_READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

INSTRUCTIONS = (
    "Fathom is the owner's knowledge base: a wiki of people, orgs, initiatives, "
    "platforms, communities (communities of practice, guilds, recurring "
    "forums), meetings and sources, with tasks. Start with search_knowledge, "
    "then read_page. Pages link as [[page-name]]. Everything here is read-only."
)


def http_enabled(cfg: FathomConfig) -> bool:
    """``mcp_server.http.enabled`` (default true): serve ``/mcp`` in ``fathom serve``."""
    http = (cfg.mcp_server or {}).get("http") or {}
    return not (isinstance(http, dict) and http.get("enabled") is False)


def exposed_groups(cfg: FathomConfig) -> tuple[list[str], list[str]]:
    """The groups ``mcp_server.expose`` turns on that exist, and warnings for
    the rest (unknown, or not built yet)."""
    raw = (cfg.mcp_server or {}).get("expose", ["read"])
    names = [raw] if isinstance(raw, str) else list(raw or [])
    on: list[str] = []
    warnings: list[str] = []
    for g in names:
        g = str(g)
        if g in BUILT_GROUPS:
            if g not in on:
                on.append(g)
        elif g in GROUPS:
            warnings.append(f"mcp_server.expose: '{g}' is not available yet")
        else:
            warnings.append(f"mcp_server.expose: unknown group '{g}'")
    return on, warnings


class _Reader:
    """The vault, search index, policy and redaction one server reads with.

    ``config.yaml`` is read again when it changes (the web UI's Settings
    write it), so a new vault or embedding model reaches MCP clients without
    a restart. A broken approvals file refuses calls; it never stops the
    server from starting."""

    def __init__(self, home: Path, cfg: FathomConfig | None = None) -> None:
        self.home = Path(home)
        self._secret_values = secret_values
        self._redactor_for = redactor_for
        self._lock = threading.Lock()
        # One search index connection: calls that use it run one at a time.
        self.index_lock = threading.Lock()
        self._indexer: Any = None
        self._indexer_open = False
        self._store: PolicyStore | None = None
        self._sig: tuple | None = self._signature() if cfg is not None else None
        self.cfg: FathomConfig = cfg if cfg is not None else load_config(self.home)
        self.vault = Vault(self.cfg.vault)

    def _signature(self) -> tuple:
        try:
            st = (self.home / "config.yaml").stat()
            sig: tuple = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = (None, None)
        return (*sig, os.environ.get("FATHOM_VAULT"))

    def refresh(self) -> None:
        """Re-read ``config.yaml`` if it changed (a bad one keeps the last good)."""
        sig = self._signature()
        with self._lock:
            if sig == self._sig:
                return
            self._sig = sig
            try:
                cfg = load_config(self.home)
            except Exception:  # noqa: BLE001 - keep serving the last good config
                return
            self.cfg = cfg
            self.vault = Vault(cfg.vault)
            self._close_indexer()

    def indexer(self) -> Any:
        with self._lock:
            if not self._indexer_open:
                self._indexer_open = True
                try:
                    self._indexer = open_indexer(
                        self.cfg, self.vault, Secrets(self.home)
                    )
                except Exception:  # noqa: BLE001 - keyword search still works
                    self._indexer = None
            return self._indexer

    def policy(self) -> Any:
        """The current policy (raises when approvals.yaml cannot be read)."""
        with self._lock:
            if self._store is None:
                self._store = PolicyStore(self.home / "approvals.yaml")
            store = self._store
        policy = store.current()
        if store.last_error is not None:
            raise store.last_error
        return policy

    def values(self) -> list[str]:
        return self._secret_values(self.home)

    def redact(self, values: list[str] | None = None) -> Callable[[Any], Any]:
        """A redactor over the secret values known now."""
        return self._redactor_for(self.values() if values is None else values)

    def _close_indexer(self) -> None:
        if self._indexer is not None and hasattr(self._indexer, "close"):
            with self.index_lock:
                self._indexer.close()
        self._indexer = None
        self._indexer_open = False

    def close(self) -> None:
        with self._lock:
            self._close_indexer()


def _in_wiki(vault: Vault, path: Path) -> bool:
    try:
        return path.resolve().is_relative_to((vault.root / "wiki").resolve())
    except OSError:
        return False


# The request being handled, for the resources with a fixed address: the SDK
# gives those no Context, and the audit line names the client.
_request: ContextVar[ServerRequestContext[Any, Any] | None] = ContextVar(
    "fathom_mcp_request", default=None
)


async def _keep_request(ctx: ServerRequestContext[Any, Any], call_next: Any) -> Any:
    token = _request.set(ctx)
    try:
        return await call_next(ctx)
    finally:
        _request.reset(token)


def _client_name(ctx: Context | ServerRequestContext[Any, Any] | None) -> str:
    try:
        info = ctx.session.client_params.client_info  # type: ignore[union-attr]
        name = str(info.name or "").strip()
    except Exception:  # noqa: BLE001 - an unnamed client is still served
        name = ""
    return "".join(ch for ch in name if ch.isprintable())[:80] or "unknown"


def _audit(home: Path, line: dict[str, Any]) -> None:
    path = Path(home) / "audit.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")


def _page_text(vault: Vault, path: Path) -> str | None:
    """A wiki page's text, or None when it is not a regular file inside
    ``wiki/`` (a link out of it, say)."""
    wiki = (vault.root / "wiki").resolve()
    try:
        real = path.resolve()
    except OSError:
        return None
    if not real.is_relative_to(wiki) or not real.is_file():
        return None
    return real.read_text(encoding="utf-8", errors="replace")


def _ref(page: str) -> str:
    ref = page.strip()
    if ref.startswith("[[") and ref.endswith("]]"):
        ref = ref[2:-2].split("|", 1)[0].split("#", 1)[0]
    return ref.removeprefix("/vault/").strip()


# -- the read tools, as plain functions over a vault ------------------------------


def page_text(vault: Vault, page: str) -> str:
    path = resolve_page(vault, _ref(page))
    text = _page_text(vault, path) if path is not None else None
    if text is None:
        return f"No page {page}"
    rel = path.relative_to(vault.root).as_posix()  # type: ignore[union-attr]
    return f"# {rel}\n\n{text}"


def pages_text(vault: Vault, folder: str | None = None, type: str | None = None) -> str:
    wiki = vault.root / "wiki"
    lines: list[str] = []
    for p in wiki_pages(vault):
        if not _in_wiki(vault, p):
            continue
        rel = p.relative_to(wiki)
        if folder and (len(rel.parts) < 2 or fold(rel.parts[0]) != fold(folder)):
            continue
        try:
            fm, _ = split_page(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        kind = str(fm.get("type") or "")
        if type and fold(kind) != fold(type):
            continue
        title = str(fm.get("title") or "").strip()
        label = f" — {title}" if title and title != p.stem else ""
        lines.append(f"- [[{p.stem}]] ({kind or 'page'}){label}")
        if len(lines) >= _LIST_LIMIT:
            lines.append(f"… (first {_LIST_LIMIT}; narrow with folder or type)")
            break
    return "\n".join(lines) or "No pages."


def portfolio_status(vault: Vault, kind: PageKind, name: str | None) -> str:
    pf = load_portfolio(vault)
    if not name:
        lines = [" | ".join(kind.columns)]
        for info, row in portfolio_rows(kind, pf, kind is PLATFORM):
            cells = [c.replace("\\|", "|") or "-" for c in row]
            cells[0] = f"[[{info.stem}]]"
            if kind.has_status:
                cells[1] = info.status or "-"
            lines.append(" | ".join(cells))
        return "\n".join(lines) if len(lines) > 1 else f"No {kind.folder}."
    infos = pf.pages(kind)
    key = fold(_ref(name))
    info = next((i for i in infos if key in (fold(i.stem), fold(i.title or ""))), None)
    if info is None:
        return f"No {kind.name} named {name}"
    text = _page_text(vault, vault.root / info.path) or ""
    problems = status_check(vault, f"{kind.folder}/{info.stem}", pf)
    if problems:
        text += "\n\n## Problems found\n" + "\n".join(f"- {p}" for p in problems)
    return text


def person_text(vault: Vault, name: str) -> str:
    key = fold(_ref(name))
    match = next(
        (
            c
            for c in load_contacts(vault, "person")
            if key == fold(c.stem) or any(key == fold(n) for n in c.names)
        ),
        None,
    )
    if match is None:
        return f"No person named {name}"
    text = _page_text(vault, vault.root / "wiki" / "people" / f"{match.stem}.md")
    people = {p["stem"]: p for p in dashboard_data(vault)["people"]}
    involved = people.get(match.stem, {})
    lines = [text or f"[[{match.stem}]]", "", "## Involved in"]
    for ref in involved.get("platforms", []):
        role = f" ({ref['role']})" if ref.get("role") else ""
        lines.append(f"- platform [[{ref.get('stem')}]]{role}")
    for ref in involved.get("initiatives", []):
        via = f" (via [[{ref['platform']}]])" if ref.get("platform") else ""
        lines.append(f"- initiative [[{ref.get('stem')}]]{via}")
    for ref in involved.get("communities", []):
        role = f" ({ref['role']})" if ref.get("role") else ""
        lines.append(f"- community [[{ref.get('stem')}]]{role}")
    for t in involved.get("open_tasks", []):
        lines.append(
            f"- {t.get('count')} open tasks on {t.get('kind')} [[{t.get('slug')}]]"
        )
    if lines[-1] == "## Involved in":
        lines.append("- nothing tagged")
    return "\n".join(lines)


def activity_text(home: Path, vault: Vault, days: int = 7) -> str:
    days = max(1, min(int(days), 90))
    since = datetime.now(UTC) - timedelta(days=days)
    lines = [f"## Vault changes (last {days} days)"]
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=vault.root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        if Path(top).resolve() != vault.root.resolve():
            raise subprocess.CalledProcessError(1, "git")  # another repo's history
        has_commits = (
            subprocess.run(
                ["git", "rev-parse", "--verify", "-q", "HEAD"],
                check=False,
                cwd=vault.root,
                capture_output=True,
            ).returncode
            == 0
        )
        out = (
            ""
            if not has_commits
            else subprocess.run(
                [
                    "git",
                    "log",
                    f"--since={since.isoformat()}",
                    "-n200",
                    "--format=%aI%x1f%s",
                ],
                cwd=vault.root,
                capture_output=True,
                text=True,
                check=True,
            ).stdout
        )
        for row in out.splitlines():
            at, _, subject = row.partition("\x1f")
            lines.append(f"- {at[:16].replace('T', ' ')} {subject}")
    except (OSError, subprocess.CalledProcessError):
        lines.append("- (no history: the vault is not a git repository)")
    if len(lines) == 1:
        lines.append("- none")
    lines += ["", "## Routine runs"]
    log = Path(home) / "routines.log"
    runs = 0
    if log.exists():
        for row in log.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                item = json.loads(row)
                at = datetime.fromisoformat(str(item.get("at")))
            except (ValueError, TypeError, AttributeError):
                continue
            if at.tzinfo is None:
                at = at.astimezone()
            if at >= since:
                runs += 1
                lines.append(
                    f"- {item.get('at', '')[:16].replace('T', ' ')} "
                    f"{item.get('routine')}: {item.get('outcome')}"
                )
    if not runs:
        lines.append("- none")
    return "\n".join(lines)


# -- the server ------------------------------------------------------------------


def build_server(
    home: Path,
    cfg: FathomConfig | None = None,
    *,
    turner: mcp_agents.Turner | None = None,
) -> MCPServer:
    """An MCP server over the Fathom home ``home`` with the exposed groups.

    ``turner`` runs a model turn on the owner's session (``fathom serve``
    passes one); without it, the ``agents`` tools say how to connect.
    The server's ``reader`` attribute holds the open search index; call
    ``server.reader.close()`` when done with it."""
    home = Path(home)
    cfg = cfg or load_config(home)
    groups, _warnings = exposed_groups(cfg)
    reader = _Reader(home, cfg)
    server = MCPServer(
        "fathom",
        instructions=INSTRUCTIONS,
        version=__version__,
        middleware=[_keep_request],
    )
    server.reader = reader  # type: ignore[attr-defined]

    def guarded(
        name: str,
        args: dict[str, Any],
        ctx: Context | ServerRequestContext[Any, Any] | None,
        fn: Callable[[], str],
    ) -> str:
        reader.refresh()
        agent = f"mcp-client:{_client_name(ctx)}"
        values = reader.values()
        redact = reader.redact(values)
        line: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "agent": agent,
            "source": SOURCE,
            "tool": name,
            "args": redact(args),
        }
        try:
            verdict = reader.policy().decide(
                ToolCall(name=name, source=SOURCE, agent=agent, args=args)
            )
        except Exception as e:  # noqa: BLE001 - fail closed
            line |= {"decision": "deny", "rule": None, "approver": "policy"}
            line["reason"] = redact(f"approvals.yaml: {e}")
            _audit(home, line)
            return f"Denied: Fathom's approval policy cannot be read ({line['reason']})"
        rule = str(verdict.rule) if verdict.rule is not None else None
        line |= {
            # An ask cannot wait here yet, so the call is refused: a deny.
            "decision": "allow" if verdict.decision == "allow" else "deny",
            "rule": rule,
            "approver": "policy",
        }
        if verdict.decision == "ask" and name in WRITE_TOOLS:
            # A write waits for the owner instead: queued, answered later.
            client = _client_name(ctx)
            try:
                item = enqueue(home, name, args, client, reason=verdict.reason)
            except Exception as e:  # noqa: BLE001 - fail closed
                line |= {"decision": "deny", "reason": redact(f"queue: {e}")}
                _audit(home, line)
                return f"Not queued: {line['reason']}"
            line |= {
                "decision": "ask",
                "approval_id": item.id,
                "reason": verdict.reason,
            }
            _audit(home, line)
            return json.dumps(
                {
                    "status": "pending_approval",
                    "approval_id": item.id,
                    "message": (
                        "Waiting for the owner's approval in Fathom. Call "
                        f'approval_status("{item.id}") later for the result; '
                        f"it expires after {EXPIRE_DAYS} days."
                    ),
                }
            )
        if verdict.decision != "allow":
            line["reason"] = verdict.reason
            if verdict.decision == "ask":
                line["policy_decision"] = "ask"
            _audit(home, line)
            if verdict.decision == "ask":
                return (
                    f"Not run: Fathom's approval policy asks before {name} for MCP "
                    "clients, and MCP calls cannot wait for approval yet. The owner "
                    f"can allow it in approvals.yaml: {{source: {SOURCE}, tool: "
                    f"{name}, decision: allow}}"
                )
            return f"Denied by Fathom's approval policy: {verdict.reason}"
        _audit(home, line)
        try:
            out = fn()
        except Exception as e:  # noqa: BLE001 - the client gets one line
            out = f"Error: {type(e).__name__}: {e}"
        out = redact(out)  # mask first: a cut secret would no longer match
        if len(out) > MAX_PAGE_CHARS:
            out = out[:MAX_PAGE_CHARS] + "\n… (truncated)"
        return out

    async def run(
        name: str,
        args: dict[str, Any],
        ctx: Context | ServerRequestContext[Any, Any] | None,
        fn: Callable[[], str],
    ) -> str:
        if ctx is None:
            ctx = _request.get()  # None outside a request: unnamed client
        return await anyio.to_thread.run_sync(lambda: guarded(name, args, ctx, fn))

    def core(name: str, args: dict[str, Any]) -> str:
        """The agents' graph and task tools, over the current vault."""
        tool = make_core_tools(reader.vault)[name]
        return str(tool.invoke({k: v for k, v in args.items() if v is not None}))

    def hits_text(result: Any) -> str:
        """Search hits under ``wiki/`` only, each snippet with cut secrets masked."""
        values = reader.values()
        lines = [
            f"- [[{h.stem}]] ({h.type}) — {mask_snippet(h.snippet, values)}"
            for h in result.hits
            if Path(h.path).parts[:1] == ("wiki",)
            and _in_wiki(reader.vault, reader.vault.root / h.path)
        ]
        if not lines:
            return "No results."
        if result.mode == "keyword" and result.note:
            lines.insert(0, f"(keyword search: {result.note})")
        return "\n".join(lines)

    def search(args: dict[str, Any]) -> str:
        filters = {k: v for k, v in args.items() if k not in ("query", "limit")}
        indexer = reader.indexer()
        if indexer is None:
            hits = ranked_keyword_search(
                reader.vault,
                args["query"],
                args["limit"],
                cfg=rank_cfg(reader.cfg),
                **filters,
            )
            return hits_text(SearchResult(hits, "keyword"))
        with reader.index_lock:
            result = indexer.search(
                args["query"], args["limit"], layer="wiki", **filters
            )
        return hits_text(result)

    def related(page: str, limit: int) -> str:
        indexer = reader.indexer()
        if indexer is None:
            return "(related pages are not available: no search index)"
        with reader.index_lock:
            result = indexer.related(_ref(page), limit)
        if not result.hits:
            return f"({result.note})" if result.note else "No results."
        return hits_text(result)

    if "read" in groups:

        @server.tool(annotations=_READ_ONLY)
        async def search_knowledge(
            query: str,
            limit: int = 10,
            type: str | None = None,
            initiative: str | None = None,
            platform: str | None = None,
            person: str | None = None,
            since: str | None = None,
            community: str | None = None,
            until: str | None = None,
            recent: bool = False,
            ctx: Context | None = None,
        ) -> str:
            """Search the owner's wiki by meaning and keywords.

            Returns `- [[page-name]] (type) — snippet` lines, best first, ranked
            again by the links between the results and a little by how new they are.
            type: only pages of this frontmatter type (person, initiative, platform, community, meeting, ...).
            initiative / platform / community / person: only pages tied to that one.
            since / until: only pages dated on or after / on or before YYYY-MM-DD.
            recent: true to favour the newest pages strongly.
            """
            args = {
                "query": query,
                "limit": max(1, min(limit, 50)),
                "type": type,
                "initiative": initiative,
                "platform": platform,
                "person": person,
                "since": since,
                "community": community,
                "until": until,
                "recent": bool(recent),
            }
            return await run("search_knowledge", args, ctx, lambda: search(args))

        @server.tool(annotations=_READ_ONLY)
        async def read_page(page: str, ctx: Context | None = None) -> str:
            """Read one wiki page (markdown with frontmatter).

            page: a page name (`ana-silva`), a title, `[[page]]` or `wiki/people/ana-silva.md`.
            """
            return await run(
                "read_page", {"page": page}, ctx, lambda: page_text(reader.vault, page)
            )

        @server.tool(annotations=_READ_ONLY)
        async def list_pages(
            folder: str | None = None,
            type: str | None = None,
            ctx: Context | None = None,
        ) -> str:
            """List wiki pages as `- [[page]] (type) — title`.

            folder: only this wiki folder (people, orgs, initiatives, platforms, communities, meetings, sources, concepts, ...).
            type: only pages of this frontmatter type.
            """
            args = {"folder": folder, "type": type}
            return await run(
                "list_pages", args, ctx, lambda: pages_text(reader.vault, folder, type)
            )

        @server.tool(annotations=_READ_ONLY)
        async def related_pages(
            page: str, limit: int = 5, ctx: Context | None = None
        ) -> str:
            """Pages semantically close to a page (needs the search index)."""
            args = {"page": page, "limit": max(1, min(limit, 50))}
            return await run(
                "related_pages", args, ctx, lambda: related(page, args["limit"])
            )

        @server.tool(annotations=_READ_ONLY)
        async def graph_neighbors(
            node: str, depth: int = 1, ctx: Context | None = None
        ) -> str:
            """Pages linked to a page in the knowledge graph, with how they link.

            depth: hops to follow (1-3).
            """
            args = {"node": node, "depth": max(1, min(depth, 3))}
            return await run(
                "graph_neighbors", args, ctx, lambda: core("graph_neighbors", args)
            )

        @server.tool(annotations=_READ_ONLY)
        async def initiative_status(
            name: str | None = None, ctx: Context | None = None
        ) -> str:
            """Initiatives: without a name, a table of all open ones (status,
            phase, platforms, tasks); with a name, its page and any problems."""
            return await run(
                "initiative_status",
                {"name": name},
                ctx,
                lambda: portfolio_status(reader.vault, INITIATIVE, name),
            )

        @server.tool(annotations=_READ_ONLY)
        async def platform_status(
            name: str | None = None, ctx: Context | None = None
        ) -> str:
            """Platforms: without a name, a table of all of them; with a name,
            its page and any problems."""
            return await run(
                "platform_status",
                {"name": name},
                ctx,
                lambda: portfolio_status(reader.vault, PLATFORM, name),
            )

        @server.tool(annotations=_READ_ONLY)
        async def community_status(
            name: str | None = None, ctx: Context | None = None
        ) -> str:
            """Communities (communities of practice, guilds, recurring forums on
            a subject): without a name, a table of the active ones (cadence,
            host, members, open tasks, last meeting); with a name, its page and
            any problems."""
            return await run(
                "community_status",
                {"name": name},
                ctx,
                lambda: portfolio_status(reader.vault, COMMUNITY, name),
            )

        @server.tool(annotations=_READ_ONLY)
        async def list_actions(
            initiative: str | None = None,
            platform: str | None = None,
            owner: str | None = None,
            due_before: str | None = None,
            include_done: bool = False,
            community: str | None = None,
            ctx: Context | None = None,
        ) -> str:
            """Tasks (action items) in the wiki, soonest due first, with flags
            for overdue, ownerless, undated or duplicated items.

            due_before: YYYY-MM-DD.
            """
            args = {
                "initiative": initiative,
                "platform": platform,
                "owner": owner,
                "due_before": due_before,
                "include_done": include_done,
                "community": community,
            }
            return await run(
                "list_actions", args, ctx, lambda: core("list_actions", args)
            )

        @server.tool(annotations=_READ_ONLY)
        async def get_person(name: str, ctx: Context | None = None) -> str:
            """A person's page and the initiatives, platforms and communities
            they are involved in."""
            return await run(
                "get_person",
                {"name": name},
                ctx,
                lambda: person_text(reader.vault, name),
            )

        @server.tool(annotations=_READ_ONLY)
        async def recent_activity(days: int = 7, ctx: Context | None = None) -> str:
            """What changed in the vault and which routines ran in the last `days` (1-90)."""
            return await run(
                "recent_activity",
                {"days": days},
                ctx,
                lambda: activity_text(home, reader.vault, days),
            )

        def resource_page(rel: str) -> str:
            text = _page_text(reader.vault, reader.vault.root / rel)
            return text if text is not None else f"No page {rel}"

        @server.resource("fathom://index", mime_type="text/markdown")
        async def index_resource() -> str:
            """The wiki's index page."""
            return await run(
                "read_page",
                {"page": "wiki/index.md"},
                None,
                lambda: resource_page("wiki/index.md"),
            )

        @server.resource("fathom://log", mime_type="text/markdown")
        async def log_resource() -> str:
            """The wiki's log of what was added and changed."""
            return await run(
                "read_page",
                {"page": "wiki/log.md"},
                None,
                lambda: resource_page("wiki/log.md"),
            )

        @server.resource("fathom://actions", mime_type="text/markdown")
        async def actions_resource() -> str:
            """Every open task, as the generated wiki/actions.md page."""
            return await run(
                "read_page",
                {"page": "wiki/actions.md"},
                None,
                lambda: resource_page("wiki/actions.md"),
            )

        @server.resource("fathom://wiki/{name}", mime_type="text/markdown")
        async def wiki_resource(name: str) -> str:
            """A wiki page by name (the file name without .md)."""
            return await run(
                "read_page", {"page": name}, None, lambda: page_text(reader.vault, name)
            )

        @server.resource("fathom://initiatives/{slug}", mime_type="text/markdown")
        async def initiative_resource(slug: str) -> str:
            """An initiative page."""
            return await run(
                "initiative_status",
                {"name": slug},
                None,
                lambda: portfolio_status(reader.vault, INITIATIVE, slug),
            )

        @server.resource("fathom://platforms/{slug}", mime_type="text/markdown")
        async def platform_resource(slug: str) -> str:
            """A platform page."""
            return await run(
                "platform_status",
                {"name": slug},
                None,
                lambda: portfolio_status(reader.vault, PLATFORM, slug),
            )

        @server.resource("fathom://communities/{slug}", mime_type="text/markdown")
        async def community_resource(slug: str) -> str:
            """A community page."""
            return await run(
                "community_status",
                {"name": slug},
                None,
                lambda: portfolio_status(reader.vault, COMMUNITY, slug),
            )

    if "capture" in groups:

        @server.tool(
            annotations=ToolAnnotations(
                read_only_hint=False,
                destructive_hint=False,
                idempotent_hint=False,
                open_world_hint=False,
            )
        )
        async def capture(
            text: str, kind: str | None = None, ctx: Context | None = None
        ) -> str:
            """Add a to-do or a note to the owner's Fathom inbox, a line to
            their worklog, or a decision to their decision log.

            kind: "todo", "note", "log" or "decision"; left out, it is a to-do
            unless the text starts with "note:", "log:" or "decision:". A
            decision says what was decided, with "#initiative/<slug>" (or
            "#platform/…", "#community/…") for what it concerns. A to-do may name its owner with
            @Name and its due date in words ("by friday", "tomorrow",
            "2026-12-18"). A worklog line says what the owner worked on ("went
            through the budget with Ana of the project billing for 45m"); the
            names in it are linked to their pages.
            """
            from fathom.core.quick_capture import VaultBusy, add_capture

            if kind not in (None, "todo", "note", "log", "decision"):
                return 'Error: kind must be "todo", "note", "log" or "decision"'
            args = {"text": text, "kind": kind}

            def do() -> str:
                try:
                    cap = add_capture(
                        reader.vault,
                        text,
                        kind,  # type: ignore[arg-type]
                        source=f"mcp:{_client_name(ctx)}",
                        wait=False,  # never hold the client for a whole turn
                    )
                except VaultBusy as e:
                    return f"Not added: {e}."
                except ValueError as e:
                    return f"Not added: {e}."
                if cap.kind == "log" and cap.logged is not None:
                    d = cap.logged.draft
                    when = d.day.isoformat() + (f" {d.time}" if d.time else "")
                    return f"Logged for {when}: {cap.text}"
                if cap.kind == "note":
                    return f"Noted in the inbox: {cap.text}"
                if cap.kind == "decision":
                    tags = "".join(f" {t}" for t in cap.tags or [])
                    return f"Logged decision: {cap.text}{tags}"
                extra = (f", owner {cap.owner}" if cap.owner else "") + (
                    f", due {cap.due.isoformat()}" if cap.due else ""
                )
                return f"Added to-do ^a-{cap.id}: {cap.text}{extra}"

            return await run("capture", args, ctx, do)

    if "write" in groups:
        writes = ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        )

        def write(name: str, args: dict[str, Any], ctx: Context | None) -> str:
            from fathom.core.worklog import VaultBusy

            try:
                return run_write(reader.vault, name, args, _client_name(ctx))
            except (WriteError, VaultBusy) as e:
                return f"Not done: {e}."

        @server.tool(annotations=writes)
        async def add_decision(
            page: str, decision: str, why: str | None = None, ctx: Context | None = None
        ) -> str:
            """File a decision on a platform, initiative or community page.

            It is added, dated and marked as filed by this client, under the
            page's "Recent decisions". Use it for a decision made while working
            (in a repository, say): what was decided, and why. The owner may be
            asked to approve it first: then the answer is
            {"status": "pending_approval", "approval_id": ...}; call
            approval_status with that id later.

            page: the page's name, title or [[link]] (e.g. "billing").
            decision: one or two sentences.
            why: the reason, optional.
            """
            args = {"page": page, "decision": decision, "why": why}
            return await run(
                "add_decision", args, ctx, lambda: write("add_decision", args, ctx)
            )

        @server.tool(annotations=writes)
        async def add_source(
            title: str, content: str, kind: str = "docs", ctx: Context | None = None
        ) -> str:
            """Save source material (a design note, a finding, an incident
            write-up) into Fathom's raw sources, for the wiki to take in.

            It is a new file that is never changed afterwards. The owner may be
            asked to approve it first (see approval_status).

            title: a short title. content: the full text (markdown).
            kind: the source folder, e.g. "docs" (default), "code", "incidents".
            """
            args = {"title": title, "content": content, "kind": kind}
            return await run(
                "add_source", args, ctx, lambda: write("add_source", args, ctx)
            )

        @server.tool(annotations=writes)
        async def update_action(
            action_id: str, done: bool, ctx: Context | None = None
        ) -> str:
            """Tick (done=true) or reopen (done=false) a task by its id (the
            part after ^a-, as list_actions shows it). The owner may be asked
            to approve it first (see approval_status)."""
            args = {"action_id": action_id, "done": done}
            return await run(
                "update_action", args, ctx, lambda: write("update_action", args, ctx)
            )

        @server.tool(
            annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False)
        )
        async def approval_status(approval_id: str, ctx: Context | None = None) -> str:
            """The state of a write call that waited for the owner's approval:
            pending, approved (with its result), rejected, failed or expired."""
            args = {"approval_id": approval_id}
            return await run(
                "approval_status",
                args,
                ctx,
                lambda: status_text(
                    queued_call(home, approval_id.strip()), approval_id
                ),
            )

    if "read" in groups:
        _add_prompts(server)

    if "agents" in groups:
        _add_agent_tools(server, home, run, turner)

    return server


_TURN = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=True,
)


def _add_agent_tools(
    server: MCPServer, home: Path, run: Callable[..., Any], turner: Any
) -> None:
    """The ``agents`` group: ask, run_agent, run_routine, agent_status, and
    ``agent_<name>`` for each agent offered when the server starts."""

    @server.tool(annotations=_TURN)
    async def ask(question: str, ctx: Context | None = None) -> str:
        """Ask Fathom's assistant, which knows the owner's work (people,
        initiatives, meetings, tasks), to answer or do something, as in
        Fathom's Chat. It costs a model turn.

        Anything that would send or change something outside Fathom waits for
        the owner: the answer is then {"status": "waiting_for_owner",
        "thread_id": ...}; call agent_status with that id later. Otherwise
        {"status": "done", "answer": ...}."""
        client = _client_name(ctx)
        args = {"question": question}
        return await run(
            "ask", args, ctx, lambda: mcp_agents.call(home, turner, client, question)
        )

    @server.tool(annotations=_TURN)
    async def run_agent(agent: str, task: str, ctx: Context | None = None) -> str:
        """Give a task to one of the Fathom agents the owner offers to other
        tools (see the agent_<name> tools, or an error lists them). Answers
        as ask does."""
        client = _client_name(ctx)
        args = {"agent": agent, "task": task}
        return await run(
            "run_agent",
            args,
            ctx,
            lambda: mcp_agents.call(home, turner, client, task, agent=agent),
        )

    @server.tool(annotations=_TURN)
    async def run_routine(name: str, ctx: Context | None = None) -> str:
        """Run one of Fathom's routines now (e.g. "daily-brief"), as its
        schedule would. Answers as ask does."""
        return await run(
            "run_routine",
            {"name": name},
            ctx,
            lambda: mcp_agents.routine(home, turner, name.strip()),
        )

    @server.tool(
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False)
    )
    async def agent_status(thread_id: str, ctx: Context | None = None) -> str:
        """Where an ask, agent or routine call that waited for the owner
        stands: still waiting_for_owner, or done with its answer."""
        return await run(
            "agent_status",
            {"thread_id": thread_id},
            ctx,
            lambda: mcp_agents.status(turner, thread_id),
        )

    try:
        offered = mcp_agents.exposed_agents(home)
    except Exception:  # noqa: BLE001 - run_agent still lists them per call
        offered = {}
    for name, description in offered.items():
        _add_agent_tool(server, home, run, turner, name, description)


def _add_agent_tool(
    server: MCPServer,
    home: Path,
    run: Callable[..., Any],
    turner: Any,
    agent: str,
    description: str,
) -> None:
    tool = "agent_" + agent.replace("-", "_")
    if tool == "agent_status":  # taken: run_agent still reaches it
        return

    async def handler(task: str, ctx: Context | None = None) -> str:
        client = _client_name(ctx)
        return await run(
            tool,
            {"task": task},
            ctx,
            lambda: mcp_agents.call(home, turner, client, task, agent=agent),
        )

    server.add_tool(
        handler,
        name=tool,
        description=(
            f"Give a task to Fathom's {agent} agent: {description} Answers as ask does."
        ).replace("  ", " "),
        annotations=_TURN,
    )


PROMPTS = {
    "daily-brief": (
        "Write my daily brief from Fathom. Use list_actions for my open and "
        "overdue tasks and what others owe me, recent_activity for the last day, "
        "and initiative_status for anything red or amber. Keep it to one screen: "
        "first what needs me today, then what changed, then what to watch."
    ),
    "meeting-prep": (
        "Prepare me for this meeting: {event}. Use search_knowledge and read_page "
        "to find the meeting's earlier notes and the people in it (get_person for "
        "each), their open tasks with me (list_actions), and the initiatives it "
        "touches. Give: who is coming and their role, open items both ways, the "
        "last decisions, and three questions to raise."
    ),
    "initiative-review": (
        "Review the initiative {initiative} from Fathom. Use initiative_status "
        "with its name, read_page for its page, list_actions for its tasks and "
        "related_pages for what links to it. Say where it stands against its "
        "plan, the risks and blockers, decisions still open, and what I should "
        "do next."
    ),
}


def _add_prompts(server: MCPServer) -> None:
    @server.prompt(name="daily-brief", description="My daily brief from Fathom.")
    def daily_brief() -> str:
        return PROMPTS["daily-brief"]

    @server.prompt(
        name="meeting-prep", description="Prepare for a meeting, from Fathom's notes."
    )
    def meeting_prep(event: str) -> str:
        return PROMPTS["meeting-prep"].format(event=event.strip())

    @server.prompt(
        name="initiative-review",
        description="Review an initiative from Fathom's status pages.",
    )
    def initiative_review(initiative: str) -> str:
        return PROMPTS["initiative-review"].format(initiative=initiative.strip())
