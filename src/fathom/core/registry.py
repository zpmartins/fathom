"""Folder-based agent registry (F-002).

An agent is a folder with ``agent.yaml`` and ``prompt.md`` (plus optional
``tools.py``, loaded only when ``tools.py`` is in its ``tools:`` list). Discovery validates each folder in isolation so one bad agent
never hides the others.
"""

from __future__ import annotations

import fnmatch
import hashlib
import importlib.util
import re
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

import yaml
from langchain_core.tools import BaseTool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

if TYPE_CHECKING:
    from fathom.core.approval_middleware import CallContext
    from fathom.core.mcp_hub import McpHub
    from fathom.core.systems import SystemGate, SystemSpec

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")

# agent.yaml tool entry -> core tool key. ``files`` and ``tools.py`` are
# handled separately (see resolve_tools).
_CORE_TOOL_MAP = {
    "search": ("search_wiki", "related"),
    "graph": ("graph_neighbors",),
    "save_source": ("save_source",),
    "lint": ("lint_scan",),
    "claims": ("claims_check", "claims_as_of"),
    "code": ("code_status", "code_read", "code_analysis"),
    "actions": ("list_actions", "update_action"),
    "portfolio": ("status_check",),
    "contacts": ("find_duplicates",),
    "meetings": ("meeting_gaps", "read_transcript"),
    "notes": ("working_notes", "add_note", "remove_note"),
    "systems": ("system_check", "list_systems"),
    "drafts": ("draft_reply",),
    "attach": ("attach_file",),
}

# Deep Agents binds these filesystem tools to every agent; a bound tool with
# one of these names would collide with them.
FILESYSTEM_TOOLS = (
    "ls",
    "read_file",
    "write_file",
    "edit_file",
    "delete",
    "glob",
    "grep",
)
_MCP_ENTRY_RE = re.compile(r"^mcp:(?P<server>[^/?]+)(?:/(?P<glob>[^?]*))?(?P<opt>\?)?$")


class AgentSpec(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(pattern=NAME_RE.pattern)
    description: str
    model: str | None = None
    enabled: bool = True
    tools: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    mcp_expose: bool = False
    prompt: str
    dir: Path


class RegistryResult(BaseModel):
    agents: list[AgentSpec] = Field(default_factory=list)
    errors: list[tuple[Path, str]] = Field(default_factory=list)


def builtin_agents_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "resources" / "agents"


def _template_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "resources" / "agent_template"


def _load_agent(folder: Path) -> AgentSpec:
    try:
        data: Any = yaml.safe_load((folder / "agent.yaml").read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark else ""
        raise ValueError(f"invalid YAML in agent.yaml{where}") from e
    if not isinstance(data, dict):
        raise ValueError("agent.yaml must be a mapping")  # noqa: TRY004
    prompt_path = folder / "prompt.md"
    if not prompt_path.is_file():
        raise ValueError("missing prompt.md")
    try:
        spec = AgentSpec(
            **data, prompt=prompt_path.read_text(encoding="utf-8"), dir=folder
        )
    except ValidationError as e:
        parts = [f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()]
        raise ValueError("; ".join(parts)) from e
    if spec.name != folder.name:
        raise ValueError(f"name '{spec.name}' must match folder name '{folder.name}'")
    return spec


def discover_agents(dirs: list[Path]) -> RegistryResult:
    """Scan ``dirs`` (absolute paths); later directories override earlier ones."""
    found: dict[str, AgentSpec] = {}
    errors: list[tuple[Path, str]] = []
    for base in dirs:
        base = Path(base)
        if not base.is_dir():
            continue
        for folder in sorted(p for p in base.iterdir() if p.is_dir()):
            if not (folder / "agent.yaml").is_file():
                continue
            try:
                spec = _load_agent(folder)
            except (ValueError, OSError) as e:
                errors.append((folder, str(e)))
                continue
            found[spec.name] = spec
    return RegistryResult(
        agents=[a for a in found.values() if a.enabled],
        errors=errors,
    )


def _load_tools_py(spec: AgentSpec) -> list[BaseTool]:
    path = spec.dir / "tools.py"
    digest = hashlib.sha1(str(path.resolve()).encode(), usedforsecurity=False).hexdigest()[:10]
    mod_name = f"fathom_agent_tools_{spec.name.replace('-', '_')}_{digest}"
    try:
        mod_spec = importlib.util.spec_from_file_location(mod_name, path)
        if mod_spec is None or mod_spec.loader is None:
            raise ImportError("cannot load module spec")
        module = importlib.util.module_from_spec(mod_spec)
        sys.modules[mod_name] = module
        try:
            mod_spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(mod_name, None)
            raise
    except Exception as e:
        raise ValueError(
            f"tools.py of agent '{spec.name}' failed to import: {e}"
        ) from e
    tools = getattr(module, "TOOLS", None)
    if not isinstance(tools, list):
        raise ValueError(f"tools.py of agent '{spec.name}' must define a TOOLS list")  # noqa: TRY004
    return list(tools)


class BoundTool(NamedTuple):
    """A tool an agent binds and its policy source, set by where it came from:
    ``builtin`` (core), ``custom`` (the agent's ``tools.py``), ``mcp:<server>``
    (the hub) or ``system:<name>`` (a ``system:`` entry). A tool's own metadata
    never decides it. ``context_of``, when set, decides each call's context
    instead (web tools: the source follows the page, see ``web_tools``)."""

    tool: BaseTool
    source: str
    context_of: Callable[[str, dict], CallContext] | None = None


def _mcp_server_of(entry: str) -> tuple[str, str | None, bool]:
    m = _MCP_ENTRY_RE.match(entry)
    if m is None:
        raise ValueError(f"invalid MCP entry '{entry}'")
    return m["server"], m["glob"], bool(m["opt"])


def referenced_mcp_servers(
    specs: list[AgentSpec], systems: dict[str, SystemSpec] | None = None
) -> list[str]:
    """Every MCP server named by an ``mcp:`` entry of ``specs`` (valid ones),
    and the server of each ``mcp`` system a ``system:`` entry names."""
    out: dict[str, None] = {}
    for spec in specs:
        for entry in spec.tools:
            if entry.startswith("mcp:") and _MCP_ENTRY_RE.match(entry):
                out[_mcp_server_of(entry)[0]] = None
        try:
            names = system_names(spec, systems or {})
        except ValueError:
            continue  # reported when the agent's tools are resolved
        for name in names:
            server = (systems or {})[name].mcp_server
            if systems and systems[name].kind == "mcp" and server:
                out[server] = None
            elif systems and systems[name].kind == "web":
                from fathom.core.web_tools import CHROME_SERVER

                out[CHROME_SERVER] = None
    return list(out)


def _mcp_tools(
    spec: AgentSpec, entry: str, hub: McpHub | None, source: str | None = None
) -> list[BoundTool]:
    try:
        server, pattern, optional = _mcp_server_of(entry)
    except ValueError:
        raise ValueError(
            f"invalid MCP entry '{entry}' in agent '{spec.name}'"
        ) from None
    if hub is None or server not in hub.server_names():
        if optional:
            return []
        raise ValueError(
            f"agent '{spec.name}': MCP server '{server}' is not configured"
        )
    tools = hub.tools(server)
    if server in hub.errors:
        if optional:
            return []
        raise ValueError(
            f"agent '{spec.name}': MCP server '{server}' failed: {hub.errors[server]}"
        )
    if pattern:
        alts = pattern.split("|")
        tools = [t for t in tools if any(fnmatch.fnmatchcase(t.name, a) for a in alts)]
    return [BoundTool(t, source or f"mcp:{server}") for t in tools]


def system_names(spec: AgentSpec, systems: dict[str, SystemSpec]) -> list[str]:
    """The registered systems ``spec``'s ``system:`` entries name (``system:*``:
    all of them). An unknown name is an error."""
    out: dict[str, None] = {}
    for entry in spec.tools:
        if not entry.startswith("system:"):
            continue
        name = entry.removeprefix("system:")
        if name == "*":
            out.update(dict.fromkeys(sorted(systems)))
        elif name in systems:
            out[name] = None
        else:
            raise ValueError(f"agent '{spec.name}': unknown system '{name}'")
    return list(out)


def _system_tools(
    spec: AgentSpec,
    systems: dict[str, SystemSpec],
    http_tool: BaseTool | None,
    hub: McpHub | None,
    gate: SystemGate | None = None,
    skipped: list[str] | None = None,
) -> list[BoundTool]:
    """Tools for the agent's ``system:`` entries, each with source
    ``system:<name>``: ``http_request`` for an ``api`` system, the tools of
    ``mcp:<mcp_server>`` for an ``mcp`` system. ``web`` systems share the
    ``chrome-devtools`` server's tools, bound once through ``wrap_web_tools``
    (their source follows the page). Under ``system:*`` a system that cannot
    be bound (MCP server missing or down) is skipped so the others still work,
    with a note in ``skipped``; named explicitly it is an error."""
    explicit = {
        e.removeprefix("system:") for e in spec.tools if e.startswith("system:")
    }
    out: list[BoundTool] = []
    web: dict[str, SystemSpec] = {}
    for name in system_names(spec, systems):
        sys_spec = systems[name]
        optional = name not in explicit
        if sys_spec.kind == "api":
            if http_tool is None:
                raise ValueError(f"agent '{spec.name}': http_request is not available")
            out.append(BoundTool(http_tool, f"system:{name}"))
        elif sys_spec.kind == "mcp":
            entry = f"mcp:{sys_spec.mcp_server}{'?' if optional else ''}"
            got = _mcp_tools(spec, entry, hub, source=f"system:{name}")
            if optional and not got and skipped is not None:
                skipped.append(
                    f"agent '{spec.name}': system '{name}' skipped: MCP server "
                    f"'{sys_spec.mcp_server}' is not configured, failed or has "
                    "no tools"
                )
            out.extend(got)
        else:
            web[name] = sys_spec
    if web:
        got = _web_tools(spec, web, explicit, hub, gate)
        if not got and skipped is not None:
            skipped.extend(
                f"agent '{spec.name}': system '{n}' skipped: the browser MCP "
                "server is not configured, failed or has no tools"
                for n in web
            )
        out.extend(got)
    return out


def _web_tools(
    spec: AgentSpec,
    web: dict[str, SystemSpec],
    explicit: set[str],
    hub: McpHub | None,
    gate: SystemGate | None,
) -> list[BoundTool]:
    from fathom.core.systems import SystemGate
    from fathom.core.web_tools import CHROME_MISSING, CHROME_SERVER, wrap_web_tools

    optional = not (explicit & set(web))
    if hub is None or CHROME_SERVER not in hub.server_names():
        if optional:
            return []
        raise ValueError(f"agent '{spec.name}': {CHROME_MISSING}")
    entry = f"mcp:{CHROME_SERVER}{'?' if optional else ''}"
    raw = [b.tool for b in _mcp_tools(spec, entry, hub)]
    if not raw:
        return []
    tools, context_of = wrap_web_tools(raw, web, gate or SystemGate(web))
    return [BoundTool(t, f"mcp:{CHROME_SERVER}", context_of) for t in tools]


def _check_collisions(spec: AgentSpec, bound: list[BoundTool]) -> list[BoundTool]:
    """Drop repeats of the same tool object; two different tools with one name
    (or a tool named like a Deep Agents filesystem tool) is an error."""
    seen: dict[str, tuple[BaseTool | None, str]] = {
        n: (None, "builtin") for n in FILESYSTEM_TOOLS
    }
    out: list[BoundTool] = []
    for b in bound:
        name = getattr(b.tool, "name", None)
        prev = seen.get(name) if isinstance(name, str) else None
        if prev is not None:
            if prev[0] is b.tool:
                continue
            raise ValueError(
                f"agent '{spec.name}': tool name '{name}' is bound twice "
                f"(from {prev[1]} and {b.source})"
            )
        if isinstance(name, str):
            seen[name] = (b.tool, b.source)
        out.append(b)
    return out


def resolve_bound_tools(
    spec: AgentSpec,
    core_tools: dict[str, BaseTool],
    hub: McpHub | None = None,
    *,
    systems: dict[str, SystemSpec] | None = None,
    http_tool: BaseTool | None = None,
    gate: SystemGate | None = None,
    skipped: list[str] | None = None,
) -> list[BoundTool]:
    """Map ``spec.tools`` to tool objects, each with its source.

    ``files`` adds nothing here (the Deep Agents filesystem tools are always
    bound; the factory blocks their write half when ``files`` is absent).
    ``tools.py`` loads the agent folder's ``tools.py`` — only when listed.
    ``mcp:<server>[/<glob>][?]`` binds the server's tools from ``hub``
    (``|`` separates glob alternatives); a trailing ``?`` makes the entry
    optional, adding nothing when the server is not configured or failed.
    ``system:<name>`` (``system:*``: every registered system) binds that
    system's tools with source ``system:<name>`` (see ``_system_tools``);
    ``gate`` holds the per-turn page budget of web systems. A system that
    ``system:*`` had to skip gets a note in ``skipped`` (when given).
    """
    out: list[BoundTool] = []
    load_py = False
    has_systems = False
    for t in spec.tools:
        if t == "files":
            continue
        if t == "tools.py":
            load_py = True
            continue
        if t.startswith("mcp:"):
            out.extend(_mcp_tools(spec, t, hub))
            continue
        if t.startswith("system:"):
            has_systems = True
            continue
        keys = _CORE_TOOL_MAP.get(t)
        if keys is None or any(k not in core_tools for k in keys):
            raise ValueError(f"unknown tool '{t}' in agent '{spec.name}'")
        out.extend(BoundTool(core_tools[k], "builtin") for k in keys)
    if has_systems:
        out.extend(_system_tools(spec, systems or {}, http_tool, hub, gate, skipped))
    if load_py:
        if not (spec.dir / "tools.py").is_file():
            raise ValueError(
                f"agent '{spec.name}' lists tools.py but {spec.dir / 'tools.py'} "
                "does not exist"
            )
        out.extend(BoundTool(t, "custom") for t in _load_tools_py(spec))
    return _check_collisions(spec, out)


def resolve_tools(
    spec: AgentSpec,
    core_tools: dict[str, BaseTool],
    hub: McpHub | None = None,
    **kwargs: Any,
) -> list[BaseTool]:
    """The tools of ``resolve_bound_tools`` without their sources."""
    return [b.tool for b in resolve_bound_tools(spec, core_tools, hub, **kwargs)]


def new_agent(name: str, dest_dir: Path) -> Path:
    """Create ``dest_dir/<name>`` from the agent template."""
    if not NAME_RE.fullmatch(name):
        raise ValueError(
            f"invalid agent name '{name}': use lowercase letters, digits, hyphens"
        )
    target = Path(dest_dir) / name
    if target.exists():
        raise FileExistsError(f"agent folder already exists: {target}")
    shutil.copytree(_template_dir(), target)
    for f in target.iterdir():
        if f.is_file():
            f.write_text(
                f.read_text(encoding="utf-8").replace("{{name}}", name),
                encoding="utf-8",
            )
    return target
