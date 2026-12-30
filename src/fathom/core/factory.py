"""Agent factory (F-002): wire config, vault, policy and registry into a Deep Agent.

Installed-API notes (Step 0; deepagents 0.7.44, langchain 1.5.2, langgraph 1.2.25):

- ``create_deep_agent(model, tools, *, system_prompt, middleware, subagents,
  skills, memory, permissions, backend, interrupt_on, ..., checkpointer, ...)``
  accepts every parameter the brief needs.
- A declarative ``SubAgent`` dict accepts ``middleware`` (custom middleware is
  spliced after the subagent's base filesystem/summarization stack), so each
  subagent is a plain dict with its own ``ApprovalMiddleware`` — the
  ``CompiledSubAgent`` fallback was NOT needed.
- ``create_deep_agent`` auto-adds a ``general-purpose`` subagent unless one is
  supplied, and that default does NOT inherit custom middleware. It would be
  an approval-policy bypass, so we always supply our own ``general-purpose``
  spec carrying ``ApprovalMiddleware(agent_name="general-purpose")``.
- Subagent ``skills`` are *source directories* (``SkillsMiddleware`` loads every
  ``<source>/<name>/SKILL.md``); there is no per-name filter. A subagent that
  lists any skills gets the shared source ``/fathom/skills/``.
- ``FilesystemBackend(virtual_mode=True)`` resolves symlinks and rejects
  targets outside its root (raising ``ValueError``, which its write/edit/delete
  do not catch). It does not know about ``raw/``, and its ``delete`` resolves
  a symlink before deleting (removing the target). ``VaultBackend`` adds the
  real-path guard for ``raw/`` and ``.git/``, unlinks symlinks themselves on
  delete, and turns every refusal into a tool error result.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from deepagents import create_deep_agent
from deepagents.backends import CompositeBackend, FilesystemBackend, StateBackend
from deepagents.backends.protocol import (
    DeleteResult,
    EditResult,
    GlobResult,
    GrepResult,
    LsResult,
    ReadResult,
    WriteResult,
)
from deepagents.backends.utils import perform_string_replacement
from deepagents.middleware.subagents import GENERAL_PURPOSE_SUBAGENT
from langgraph.graph.state import CompiledStateGraph

from fathom.core.approval_middleware import (
    ApprovalMiddleware,
    CallContext,
    current_call,
)
from fathom.core.config import FathomConfig, fathom_home
from fathom.core.http_tool import make_http_request_tool
from fathom.core.limits import TokenLimits
from fathom.core.mcp_config import redact_secrets
from fathom.core.mcp_hub import McpHub
from fathom.core.mcp_tools import ToolPermissions
from fathom.core.models import chat_model_for
from fathom.core.notes import all_notes_sections
from fathom.core.outside_content import OutsideContentGuard
from fathom.core.policy import PolicyStore, locked_floor
from fathom.core.redaction import config_secret_names
from fathom.core.registry import (
    FILESYSTEM_TOOLS,
    AgentSpec,
    BoundTool,
    builtin_agents_dir,
    discover_agents,
    referenced_mcp_servers,
    resolve_bound_tools,
    system_names,
)
from fathom.core.search.indexer import Indexer
from fathom.core.secrets import Secrets
from fathom.core.settings_guard import SettingsGuard
from fathom.core.systems import SystemGate, SystemSpec, load_systems
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault

RESOURCES_DIR = Path(__file__).resolve().parent.parent / "resources"
ORCHESTRATOR = "orchestrator"


def _case_insensitive(root: Path) -> bool:
    """Best-effort probe: does ``root``'s filesystem ignore case? Unknown → True."""
    name = root.name
    alt = name.swapcase()
    if alt == name:
        return True  # cannot probe without letters; fail closed (case-fold)
    try:
        return os.path.samefile(root, root.parent / alt)
    except OSError:
        return False


class VaultBackend(FilesystemBackend):
    """``/vault/`` backend: refuses writes whose real path is in raw/, .git/ or
    outside, and reads (read/ls/glob/grep) whose real path is in .git/; .git
    entries are also dropped from ls/glob/grep results.

    The check compares the resolved path's first component under the vault
    root against ``raw`` / ``.git`` (case-folded on case-insensitive
    filesystems), so it works even when those folders do not exist yet. Hard
    links are not detected.
    """

    _PROTECTED = ("raw", ".git")
    _SYSTEMS = ("wiki", "systems")
    _SYSTEMS_ERROR = (
        "Error: refused '{}': it reaches wiki/systems/ through a link; system "
        "pages are settings, which only the owner changes (Settings → Systems)"
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._fold = _case_insensitive(self.cwd)

    def _location_error(self, path: Path, file_path: str) -> str | None:
        try:
            rel = path.relative_to(self.cwd)
        except ValueError:
            return f"Error: refused '{file_path}': outside the vault"
        if not rel.parts:
            return f"Error: refused '{file_path}': the vault root cannot be modified"
        first = rel.parts[0].casefold() if self._fold else rel.parts[0]
        if first in self._PROTECTED:
            return f"Error: refused '{file_path}': resolves into {rel.parts[0]}/, which is read-only"
        return None

    def _refusal(self, file_path: str, tool: str = "write_file") -> str | None:
        try:
            resolved = self._resolve_path(file_path)
        except (ValueError, OSError, RuntimeError) as e:
            return f"Error: refused '{file_path}': {e}"
        return self._location_error(resolved, file_path) or self._systems_error(
            resolved, file_path, tool
        )

    # -- links into wiki/systems/ ------------------------------------------

    def _rel_parts(self, path: Path) -> tuple[str, ...]:
        parts = path.relative_to(self.cwd).parts
        return tuple(p.casefold() for p in parts) if self._fold else parts

    def _systems_error(self, path: Path, file_path: str, tool: str) -> str | None:
        """Refuse a change whose virtual path is outside ``wiki/systems/`` but
        whose real file is a system page: through a symlink (file or folder),
        or a hard link to a page. The approval middleware's locked floor sees
        only the virtual path, so the link would get past it.
        A ``delete`` that would remove ``wiki/systems/`` or a folder holding it
        is refused the same way."""
        if locked_floor(tool, {"file_path": "/vault/" + file_path.lstrip("/")}):
            return None  # the path itself is a system page: the floor denies
        try:
            parts = self._rel_parts(path)
        except ValueError:
            return None  # outside the vault: _location_error reports it
        n = len(self._SYSTEMS)
        if parts[:n] == self._SYSTEMS or (
            tool == "delete" and parts == self._SYSTEMS[: len(parts)]
        ):
            return self._SYSTEMS_ERROR.format(file_path)
        if tool != "delete" and self._hard_linked_page(path):
            return self._SYSTEMS_ERROR.format(file_path)
        return None

    def _hard_linked_page(self, path: Path) -> bool:
        """``path`` is a regular file sharing its inode with a system page."""
        try:
            st = path.lstat()
        except OSError:
            return False
        if not path.is_file() or path.is_symlink() or st.st_nlink < 2:
            return False
        systems = self.cwd.joinpath(*self._SYSTEMS)
        if not systems.is_dir():
            return False
        for root, _dirs, files in os.walk(systems):
            for name in files:
                try:
                    other = os.lstat(os.path.join(root, name))
                except OSError:
                    continue
                if (other.st_dev, other.st_ino) == (st.st_dev, st.st_ino):
                    return True
        return False

    # -- reads: .git/ is never readable ------------------------------------

    def _is_git(self, part: str) -> bool:
        return (part.casefold() if self._fold else part) == ".git"

    def _read_refusal(self, file_path: str | None) -> str | None:
        """Refuse reads whose real path is inside .git/ (other errors: upstream)."""
        if file_path is None:
            return None
        try:
            rel = self._resolve_path(file_path).relative_to(self.cwd)
        except (ValueError, OSError, RuntimeError):
            return None  # upstream reports outside-root / invalid paths itself
        if rel.parts and self._is_git(rel.parts[0]):
            return f"Error: refused '{file_path}': .git/ is not readable"
        return None

    def _in_git(self, vpath: str) -> bool:
        parts = PurePosixPath("/" + vpath.lstrip("/")).parts
        return len(parts) > 1 and self._is_git(parts[1])

    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        if (err := self._read_refusal(file_path)) is not None:
            return ReadResult(error=err)
        return super().read(file_path, offset, limit)

    def ls(self, path: str) -> LsResult:
        if (err := self._read_refusal(path)) is not None:
            return LsResult(error=err)
        res = super().ls(path)
        if res.entries is not None:
            res.entries = [e for e in res.entries if not self._in_git(e["path"])]
        return res

    def glob(self, pattern: str, path: str | None = None) -> GlobResult:
        if (err := self._read_refusal(path)) is not None:
            return GlobResult(error=err)
        res = super().glob(pattern, path)
        if res.matches is not None:
            res.matches = [m for m in res.matches if not self._in_git(m["path"])]
        return res

    def grep(
        self,
        pattern: str,
        path: str | None = None,
        glob: str | None = None,
        **kwargs: Any,
    ) -> GrepResult:
        if (err := self._read_refusal(path)) is not None:
            return GrepResult(error=err)
        res = super().grep(pattern, path, glob, **kwargs)
        if res.matches is not None:
            res.matches = [m for m in res.matches if not self._in_git(m["path"])]
        return res

    # -- writes ---------------------------------------------------------------

    # -- working notes: owner text, changed only by add_note / remove_note ----

    _NOTES_ERROR = "Error: working notes change only through add_note or remove_note"
    _UNREADABLE_UTF8 = (
        "Error: cannot check the page's working notes (not valid UTF-8); not changed"
    )
    _UNREADABLE = "Error: cannot check the page's working notes (cannot read the page); not changed"

    def _read_current(self, file_path: str) -> tuple[str | None, str | None]:
        """``(text, None)`` ("" if absent), or ``(None, error)`` when the page
        cannot be read: the guard then refuses the change (fails closed)."""
        try:
            path = self._resolve_path(file_path)
            if not path.exists():
                return "", None
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(fd, "r", encoding="utf-8") as f:
                return f.read(), None
        except UnicodeDecodeError:
            return None, self._UNREADABLE_UTF8
        except (OSError, ValueError, RuntimeError):
            return None, self._UNREADABLE

    def _changes_notes(self, old: str, new: str) -> bool:
        return all_notes_sections(old) != all_notes_sections(new)

    def write(self, file_path: str, content: str) -> WriteResult:
        if (err := self._refusal(file_path, "write_file")) is not None:
            return WriteResult(error=err)
        old, err = self._read_current(file_path)
        if old is None:
            return WriteResult(error=err)
        if self._changes_notes(old, content):
            return WriteResult(error=self._NOTES_ERROR)
        return super().write(file_path, content)

    def edit(
        self,
        file_path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> EditResult:
        if (err := self._refusal(file_path, "edit_file")) is not None:
            return EditResult(error=err)
        old, err = self._read_current(file_path)
        if old is None:
            return EditResult(error=err)
        if old:  # mirror the upstream replacement to see the result
            o = old_string.replace("\r\n", "\n").replace("\r", "\n")
            n = new_string.replace("\r\n", "\n").replace("\r", "\n")
            result = perform_string_replacement(old, o, n, replace_all)
            if not isinstance(result, str) and self._changes_notes(old, result[0]):
                return EditResult(error=self._NOTES_ERROR)
        return super().edit(file_path, old_string, new_string, replace_all)

    def delete(self, file_path: str) -> DeleteResult:
        # Upstream resolves symlinks before deleting, so deleting a link would
        # remove its target. A symlink leaf is unlinked itself, never followed.
        vpath = PurePosixPath("/" + file_path.lstrip("/"))
        if vpath.name and ".." not in vpath.parts:
            try:
                link = self._resolve_path(str(vpath.parent)) / vpath.name
            except (ValueError, OSError, RuntimeError):
                link = None
            if link is not None and link.is_symlink():
                if (err := self._location_error(link, file_path)) is not None:
                    return DeleteResult(error=err)
                try:
                    link.unlink()
                except OSError as e:
                    return DeleteResult(error=f"Error deleting '{file_path}': {e}")
                return DeleteResult(path=file_path)
        if (err := self._refusal(file_path, "delete")) is not None:
            return DeleteResult(error=err)
        return super().delete(file_path)


class ReadOnlyBackend(FilesystemBackend):
    """``/fathom/`` backend: product resources are never writable by agents."""

    def write(self, file_path: str, content: str) -> WriteResult:
        return WriteResult(error=f"Error: refused '{file_path}': /fathom/ is read-only")

    def edit(self, file_path: str, *args: Any, **kwargs: Any) -> EditResult:
        return EditResult(error=f"Error: refused '{file_path}': /fathom/ is read-only")

    def delete(self, file_path: str) -> DeleteResult:
        return DeleteResult(
            error=f"Error: refused '{file_path}': /fathom/ is read-only"
        )


def make_backend(vault: Vault) -> CompositeBackend:
    return CompositeBackend(
        default=StateBackend(),
        routes={
            "/vault/": VaultBackend(root_dir=vault.root, virtual_mode=True),
            "/fathom/": ReadOnlyBackend(root_dir=RESOURCES_DIR, virtual_mode=True),
        },
    )


def orchestrator_prompt() -> str:
    return (RESOURCES_DIR / "orchestrator.md").read_text(encoding="utf-8")


def agent_search_path(cfg: FathomConfig, home: Path) -> list[Path]:
    """Built-ins first, then ``orchestrator.agents_dirs`` (relative → Fathom home)."""
    dirs = [builtin_agents_dir()]
    for d in cfg.orchestrator.agents_dirs:
        d = Path(d)
        dirs.append(d if d.is_absolute() else Path(home) / d)
    return dirs


def settings_guard_for(cfg: FathomConfig, vault: Vault, home: Path) -> SettingsGuard:
    """The settings guard for this home: the home and the configured agents
    folders are off limits, and so is the web server's own address."""
    dirs = agent_search_path(cfg, home)[1:]  # the built-ins are read-only anyway
    return SettingsGuard.for_home(
        home, vault.root, dirs, web=(cfg.web.host, cfg.web.port)
    )


def build_agent(
    cfg: FathomConfig,
    vault: Vault,
    store: PolicyStore,
    secrets: Secrets,
    checkpointer: Any,
    *,
    home: Path | None = None,
    errors: list[tuple[Path, str]] | None = None,
    indexer: Indexer | None = None,
    hub: McpHub | None = None,
    gate: SystemGate | None = None,
    warnings: list[str] | None = None,
) -> CompiledStateGraph:
    """Build the orchestrator graph with one subagent per registered agent.

    MCP tools (``mcp:`` entries, served by ``hub``) are bound only to the
    agents that list them; the orchestrator delegates to those agents.
    Registry problems (invalid folders, unresolvable tools, reserved names) are
    non-fatal: the agent is skipped and ``(path, message)`` is appended to
    ``errors`` when a list is given.

    ``system:`` entries bind the tools of the systems in ``gate.systems``
    (loaded from the vault when no gate is given); the gate's per-turn counts
    are the caller's to reset. A system that ``system:*`` had to skip is
    named in ``warnings`` when a list is given (else in ``errors``).
    """
    home = Path(home) if home is not None else fathom_home()
    registry = discover_agents(agent_search_path(cfg, home))
    errors = errors if errors is not None else []
    errors.extend(registry.errors)
    audit_path = home / "audit.jsonl"
    gate = gate if gate is not None else SystemGate(load_systems(vault)[0])
    systems = gate.systems
    secret_names = config_secret_names(cfg, systems)
    core = make_core_tools(
        vault,
        indexer,
        home=home,
        secrets=secrets,
        secret_names=secret_names,
        hub=hub,
    )
    orch_model = chat_model_for(cfg, cfg.orchestrator.model, secrets, home)
    sub_core = {k: v for k, v in core.items() if k != "ask_user"}
    http_tool = make_http_request_tool(systems, secrets)
    if hub is not None:  # all at once: N failing servers cost one timeout
        hub.start(referenced_mcp_servers(registry.agents, systems))

    # Shared by every agent's middleware: the owner's MCP tool settings and
    # the locked floor that keeps agents away from Fathom's settings.
    tool_permissions = ToolPermissions(home)
    guard = settings_guard_for(cfg, vault, home)
    # Marks conversations that read outside content (mail, web pages, other
    # systems); their outbound calls then ask (``outside_content``).
    outside = OutsideContentGuard(home / "state.sqlite")

    def mask(text: str) -> str:
        """``text`` with every known secret value masked (approvals, audit)."""
        if secrets is not None:
            text = redact_secrets(text, secrets, secret_names)
        return hub.redact(text) if hub is not None else text

    def approval(
        agent: str,
        sources: dict[str, str] | None = None,
        blocked: frozenset[str] = frozenset(),
        allowed_systems: frozenset[str] = frozenset(),
        contexts: dict[str, Callable[[str, dict], CallContext]] | None = None,
    ) -> ApprovalMiddleware:
        return ApprovalMiddleware(
            store,
            agent,
            context_of=system_context_of(
                sources or {}, systems, gate, allowed_systems, contexts
            ),
            audit_path=audit_path,
            blocked_tools=blocked,
            answers_db=home / "state.sqlite",
            mask=mask,
            tool_permissions=tool_permissions,
            guard=guard,
            outside=outside,
        )

    def limit(agent: str, model: str | None = None) -> TokenLimits:
        return TokenLimits(home, cfg, agent, model or cfg.orchestrator.model)

    subagents: list[dict[str, Any]] = [
        {
            **GENERAL_PURPOSE_SUBAGENT,
            "model": orch_model,
            "tools": list(sub_core.values()),
            "skills": ["/fathom/skills/"],
            "middleware": [
                limit(GENERAL_PURPOSE_SUBAGENT["name"]),
                approval(GENERAL_PURPOSE_SUBAGENT["name"]),
            ],
        }
    ]
    skipped: list[str] = []
    for spec in registry.agents:
        if spec.name in (ORCHESTRATOR, GENERAL_PURPOSE_SUBAGENT["name"]):
            errors.append((spec.dir, f"agent name '{spec.name}' is reserved"))
            continue
        try:
            sub = _subagent(
                cfg,
                spec,
                sub_core,
                secrets,
                orch_model,
                approval,
                hub,
                systems,
                http_tool,
                gate,
                skipped,
                home=home,
            )
        except Exception as e:  # noqa: BLE001 - one bad agent never breaks the rest
            errors.append((spec.dir, str(e)))
            continue
        finally:
            if warnings is not None:
                warnings.extend(skipped)
            else:
                errors.extend((spec.dir, note) for note in skipped)
            skipped.clear()
        sub["middleware"].insert(0, limit(spec.name, spec.model))
        subagents.append(sub)

    # Remote agents over A2A (F-042): one tool for the main agent, decided by
    # each agent's own Run / Ask me / Block setting.
    from fathom.core import remote_agents

    orch_tools = list(core.values())
    orch_contexts: dict[str, Callable[[str, dict], CallContext]] = {}
    try:
        remote_tool = remote_agents.make_tool(home)
    except remote_agents.RemoteAgentError as e:
        errors.append((home / remote_agents.FILE, str(e)))
        remote_tool = None
    if remote_tool is not None:
        orch_tools.append(remote_tool)
        orch_contexts[remote_tool.name] = remote_agents.tool_context

    graph = create_deep_agent(
        model=orch_model,
        tools=orch_tools,
        system_prompt=orchestrator_prompt(),
        subagents=subagents,  # pyright: ignore[reportArgumentType] (deepagents SubAgent TypedDicts)
        backend=make_backend(vault),
        memory=["/vault/AGENTS.md"],
        skills=["/fathom/skills/"],
        middleware=[
            limit(ORCHESTRATOR),
            approval(ORCHESTRATOR, contexts=orch_contexts),
        ],
        checkpointer=checkpointer,
    )
    return graph


def default_context_of(
    sources: dict[str, str],
) -> Callable[[str, dict], CallContext]:
    """Context from the bound tools: ``sources`` maps a tool name to the source
    its origin gave it (``custom``, ``mcp:<server>``); unlisted → ``builtin``."""

    def context_of(name: str, args: dict) -> CallContext:
        return CallContext(source=sources.get(name, "builtin"))

    return context_of


def system_context_of(
    sources: dict[str, str],
    systems: dict[str, SystemSpec],
    gate: SystemGate,
    allowed: frozenset[str],
    contexts: dict[str, Callable[[str, dict], CallContext]] | None = None,
) -> Callable[[str, dict], CallContext]:
    """``default_context_of`` plus systems. ``http_request`` (bound from a
    ``system:`` entry) takes its source from ``args['system']``, carries the
    system's limits for ``when`` conditions and the gate's floor; a system this
    agent does not bind is denied. An unknown system gets ``builtin`` and no
    floor (the tool refuses it). Other system tools get their system's limits.
    A tool in ``contexts`` (web tools) is decided by its own ``context_of``.
    """
    base = default_context_of(sources)
    contexts = contexts or {}

    def context_of(name: str, args: dict) -> CallContext:
        if name in contexts:
            return contexts[name](name, args)
        source = sources.get(name, "builtin")
        if not source.startswith("system:"):
            return base(name, args)
        if name == "http_request":
            system = args.get("system")
            spec = systems.get(system) if isinstance(system, str) else None
            if spec is None:
                return CallContext(source="builtin")
            ctx = {
                "source": f"system:{spec.name}",
                "system": spec.model_dump(mode="json"),
            }
            if spec.name not in allowed:
                return CallContext(
                    **ctx,
                    floor="deny",
                    floor_reason=f"system {spec.name} is not bound to this agent",
                )
            call = current_call()
            floor = gate.check(
                name,
                args,
                spec,
                call_id=call.id if call else None,
                messages=call.messages if call else (),
            )
            if floor is None:
                return CallContext(**ctx)
            return CallContext(**ctx, floor=floor[0], floor_reason=floor[1])
        spec = systems.get(source.removeprefix("system:"))
        return CallContext(
            source=source,
            system=spec.model_dump(mode="json") if spec is not None else None,
            mcp_server=spec.mcp_server if spec is not None else None,
        )

    return context_of


def tool_sources(bound: list[BoundTool]) -> dict[str, str]:
    """Name → source for every bound tool that is not builtin."""
    return {b.tool.name: b.source for b in bound if b.source != "builtin"}


def tool_contexts(
    bound: list[BoundTool],
) -> dict[str, Callable[[str, dict], CallContext]]:
    """Name → ``context_of`` for the bound tools that decide their own context."""
    return {b.tool.name: b.context_of for b in bound if b.context_of is not None}


def hub_error_entries(
    home: Path, hub: McpHub, errors: list[tuple[Path, str]]
) -> list[tuple[Path, str]]:
    """One ``mcp.json`` line per failed server not already named in ``errors``
    (a required entry on a failed server is reported by its agent)."""
    return [
        (Path(home) / "mcp.json", f"MCP server '{name}' failed: {err}")
        for name, err in sorted(hub.errors.items())
        if not any(f"MCP server '{name}' failed:" in m for _, m in errors)
    ]


def _subagent(
    cfg,
    spec: AgentSpec,
    sub_core,
    secrets,
    orch_model,
    approval,
    hub,
    systems,
    http_tool,
    gate=None,
    skipped: list[str] | None = None,
    home: Path | None = None,
) -> dict[str, Any]:
    bound = resolve_bound_tools(
        spec,
        sub_core,
        hub,
        systems=systems,
        http_tool=http_tool,
        gate=gate,
        skipped=skipped,
    )
    tools = [b.tool for b in bound]
    model = chat_model_for(cfg, spec.model, secrets, home) if spec.model else orch_model
    return {
        "name": spec.name,
        "description": spec.description,
        "system_prompt": spec.prompt,
        "tools": tools,
        "model": model,
        "skills": ["/fathom/skills/"] if spec.skills else [],
        "middleware": [
            approval(
                spec.name,
                tool_sources(bound),
                _blocked_tools(spec),
                frozenset(system_names(spec, systems)),
                tool_contexts(bound),
            )
        ],
    }


# Deep Agents binds its filesystem tools to every subagent; without ``files``
# in ``tools:`` an agent keeps the read half and loses the write half.
FILE_WRITE_TOOLS = frozenset({"write_file", "edit_file", "delete"})


def _blocked_tools(spec: AgentSpec) -> frozenset[str]:
    return frozenset() if "files" in spec.tools else FILE_WRITE_TOOLS


@dataclass(frozen=True)
class BindableTool:
    """One tool an agent binds, for ``fathom approvals tools``."""

    agent: str
    name: str
    source: str
    blocked: bool = False  # refused for this agent whatever the policy says
    tool: Any = None  # the tool object, for its server hints (None: built in)


def bindable_tools(
    cfg: FathomConfig,
    vault: Vault,
    home: Path,
    hub: McpHub | None,
    errors: list[tuple[Path, str]] | None = None,
) -> list[BindableTool]:
    """Every tool each agent (orchestrator and general-purpose included) binds.

    Mirrors ``build_agent`` without building models: the Deep Agents
    filesystem tools are bound everywhere (their write half blocked without
    ``files``), the orchestrator also has ``task`` and ``ask_user``, and MCP
    tools come only from the agents' ``mcp:`` entries.
    """
    errors = errors if errors is not None else []
    registry = discover_agents(agent_search_path(cfg, home))
    errors.extend(registry.errors)
    core = make_core_tools(vault)
    sub_core = {k: v for k, v in core.items() if k != "ask_user"}
    systems, _ = load_systems(vault)
    http_tool = make_http_request_tool(systems, Secrets(home))
    out: list[BindableTool] = []
    if hub is not None:
        hub.start(referenced_mcp_servers(registry.agents, systems))

    def add(agent: str, bound: list[BoundTool], blocked: frozenset[str]) -> None:
        sources = tool_sources(bound)
        objects = {b.tool.name: b.tool for b in bound}
        names = [*FILESYSTEM_TOOLS, *(b.tool.name for b in bound)]
        for name in dict.fromkeys(names):
            out.append(
                BindableTool(
                    agent,
                    name,
                    sources.get(name, "builtin"),
                    name in blocked,
                    objects.get(name),
                )
            )

    def builtin(tools: dict[str, Any]) -> list[BoundTool]:
        return [BoundTool(t, "builtin") for t in tools.values()]

    add(ORCHESTRATOR, builtin(core), frozenset())
    out.append(BindableTool(ORCHESTRATOR, "task", "builtin"))
    add(GENERAL_PURPOSE_SUBAGENT["name"], builtin(sub_core), frozenset())
    for spec in registry.agents:
        if spec.name in (ORCHESTRATOR, GENERAL_PURPOSE_SUBAGENT["name"]):
            errors.append((spec.dir, f"agent name '{spec.name}' is reserved"))
            continue
        skipped: list[str] = []
        try:
            bound = resolve_bound_tools(
                spec,
                sub_core,
                hub,
                systems=systems,
                http_tool=http_tool,
                skipped=skipped,
            )
        except Exception as e:  # noqa: BLE001 - report, never crash the listing
            errors.append((spec.dir, str(e)))
            continue
        finally:
            errors.extend((spec.dir, note) for note in skipped)
        add(spec.name, bound, _blocked_tools(spec))
    return out
