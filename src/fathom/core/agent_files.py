"""Share and register agents (F-022): export, import, duplicate.

Two file forms:

- **One file**, ``<name>.agent.yaml``: the ``agent.yaml`` keys plus
  ``prompt:`` (the same form a plugin ships its agents in) and, optionally,
  ``approvals:`` (the owner's rules that name the agent). Exported for any
  agent whose folder holds only ``agent.yaml`` and ``prompt.md``.
- **A folder**, as a ``.zip`` (or a folder on disk for the CLI): the whole
  agent folder, ``tools.py`` included. A folder that holds several agent
  folders imports each.

Importing never runs anything. It checks the bundle the way the registry
loads it, in a scratch folder, before the agent lands in the first
``orchestrator.agents_dirs`` folder. Python code (``tools.py``, any ``.py``)
runs inside Fathom once the agent loads, so it is refused unless the owner
says ``allow_code``. Approval rules in a file are added only with
``with_approvals``, always for this agent alone and never one that allows
every tool. A name a plugin owns is refused (turn the plugin off, or import
under another name); a name you already have needs ``replace``.
"""

from __future__ import annotations

import io
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from fathom.core.registry import NAME_RE, _load_agent, builtin_agents_dir
from fathom.core.settings import (
    SettingsError,
    _agent_dirs,
    _ruamel,
    list_agents,
    user_agents_dir,
)

MAX_FILES = 40
MAX_FILE_BYTES = 512 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
PLUGIN_MARKER = ".fathom-plugin"
_SKIP_PARTS = {"__pycache__", "__MACOSX", ".git"}
_AGENT_KEYS = (
    "name",
    "description",
    "model",
    "enabled",
    "tools",
    "skills",
    "mcp_expose",
)


@dataclass
class Bundle:
    """An agent read from a file or folder, not yet installed."""

    name: str
    files: dict[str, bytes]  # relative posix path -> bytes; has agent.yaml, prompt.md
    approvals: list[dict[str, Any]] = field(default_factory=list)

    @property
    def has_code(self) -> bool:
        return any(p.endswith(".py") for p in self.files)


def _check_sizes(files: dict[str, bytes]) -> None:
    if len(files) > MAX_FILES:
        raise SettingsError(f"an agent holds at most {MAX_FILES} files")
    if sum(len(b) for b in files.values()) > MAX_TOTAL_BYTES:
        raise SettingsError(f"an agent is at most {MAX_TOTAL_BYTES // 1024 // 1024} MB")
    for p, b in files.items():
        if len(b) > MAX_FILE_BYTES:
            raise SettingsError(f"{p} is larger than {MAX_FILE_BYTES // 1024} KB")


def _safe_rel(name: str) -> str | None:
    """A zip member's path, or None to skip it; raises for an unsafe path."""
    p = PurePosixPath(name.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts or (p.parts and ":" in p.parts[0]):
        raise SettingsError(f"unsafe path in the zip: {name!r}")
    if any(part in _SKIP_PARTS or part.startswith(".") for part in p.parts):
        return None
    return str(p)


def _where(e: yaml.YAMLError) -> str:
    mark = getattr(e, "problem_mark", None)
    return f" (line {mark.line + 1}; quote values such as 'mcp:x?')" if mark else ""


def _name_of(agent_yaml: bytes) -> str:
    try:
        data = yaml.safe_load(agent_yaml.decode("utf-8"))
    except UnicodeDecodeError:
        raise SettingsError("agent.yaml is not UTF-8 text") from None
    except yaml.YAMLError as e:
        raise SettingsError(f"agent.yaml is not valid YAML{_where(e)}") from None
    if not isinstance(data, dict) or not isinstance(data.get("name"), str):
        raise SettingsError("agent.yaml needs a name")
    return data["name"]


def _split_groups(files: dict[str, bytes]) -> list[dict[str, bytes]]:
    """One file map per agent: the root (when it has agent.yaml) or each top
    folder with an agent.yaml (one level, or one wrapper folder deeper)."""
    if "agent.yaml" in files:
        return [files]
    tops = sorted({p.split("/", 1)[0] for p in files if "/" in p})
    groups = []
    for top in tops:
        sub = {
            p.split("/", 1)[1]: b for p, b in files.items() if p.startswith(top + "/")
        }
        if "agent.yaml" in sub:
            groups.append(sub)
        elif len(tops) == 1:
            groups.extend(_split_groups(sub))
    if not groups:
        raise SettingsError(
            "no agent.yaml found: an agent folder holds agent.yaml and prompt.md"
        )
    return groups


def _bundle(files: dict[str, bytes], approvals: list[Any] | None = None) -> Bundle:
    if "prompt.md" not in files:
        raise SettingsError("the agent has no prompt.md")
    _check_sizes(files)
    rules = [r for r in approvals or [] if isinstance(r, dict)]
    return Bundle(name=_name_of(files["agent.yaml"]), files=files, approvals=rules)


def read_yaml(data: bytes) -> Bundle:
    """The one-file form: agent.yaml keys plus ``prompt`` (and ``approvals``)."""
    if len(data) > MAX_FILE_BYTES:
        raise SettingsError(f"the file is larger than {MAX_FILE_BYTES // 1024} KB")
    try:
        doc = yaml.safe_load(data.decode("utf-8"))
    except UnicodeDecodeError:
        raise SettingsError("the file is not UTF-8 text") from None
    except yaml.YAMLError as e:
        raise SettingsError(f"the file is not valid YAML{_where(e)}") from None
    if not isinstance(doc, dict):
        raise SettingsError("the file must be a YAML mapping")
    prompt = doc.pop("prompt", None)
    approvals = doc.pop("approvals", None)
    doc.pop("fathom_agent", None)
    if not isinstance(prompt, str) or not prompt.strip():
        raise SettingsError(
            "a one-file agent needs a prompt: key (or share the folder as a .zip)"
        )
    if approvals is not None and not isinstance(approvals, list):
        raise SettingsError("approvals must be a list of rules")
    agent = {k: doc[k] for k in _AGENT_KEYS if k in doc}
    unknown = sorted(set(doc) - set(_AGENT_KEYS))
    if unknown:
        raise SettingsError(f"unknown keys in the agent file: {', '.join(unknown)}")
    text = yaml.safe_dump(agent, sort_keys=False, allow_unicode=True)
    files = {"agent.yaml": text.encode(), "prompt.md": prompt.strip().encode() + b"\n"}
    return _bundle(files, approvals)


def read_zip(data: bytes) -> list[Bundle]:
    """Every agent folder in a ``.zip``."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise SettingsError("not a valid .zip file") from None
    files: dict[str, bytes] = {}
    total = 0
    with zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            if stat.S_ISLNK(info.external_attr >> 16):
                raise SettingsError(f"the zip holds a link: {info.filename!r}")
            rel = _safe_rel(info.filename)
            if rel is None:
                continue
            if info.file_size > MAX_FILE_BYTES:
                raise SettingsError(f"{rel} is larger than {MAX_FILE_BYTES // 1024} KB")
            total += info.file_size
            if total > MAX_TOTAL_BYTES * 4 or len(files) >= MAX_FILES * 8:
                raise SettingsError("the zip is too large for agents")
            files[rel] = zf.read(info)
    return [_bundle(g) for g in _split_groups(files)]


def read_folder(path: Path) -> list[Bundle]:
    """An agent folder, or a folder of agent folders, on disk."""
    path = Path(path).expanduser()
    if not path.is_dir():
        raise SettingsError(f"not a folder: {path}")
    files: dict[str, bytes] = {}
    for p in sorted(path.rglob("*")):
        rel = p.relative_to(path)
        if any(part in _SKIP_PARTS or part.startswith(".") for part in rel.parts):
            continue
        if p.is_symlink():
            raise SettingsError(f"the folder holds a link: {rel}")
        if p.is_file():
            if p.stat().st_size > MAX_FILE_BYTES:
                raise SettingsError(f"{rel} is larger than {MAX_FILE_BYTES // 1024} KB")
            files[rel.as_posix()] = p.read_bytes()
            if len(files) > MAX_FILES * 8:
                raise SettingsError("the folder holds too many files for agents")
    return [_bundle(g) for g in _split_groups(files)]


def read_any(data: bytes, filename: str = "") -> list[Bundle]:
    """A ``.zip`` (by its bytes) or the one-file YAML form."""
    if data[:4] == b"PK\x03\x04" or filename.lower().endswith(".zip"):
        return read_zip(data)
    return [read_yaml(data)]


def read_path(path: Path) -> list[Bundle]:
    path = Path(path).expanduser()
    if path.is_dir():
        return read_folder(path)
    if not path.is_file():
        raise SettingsError(f"no such file or folder: {path}")
    return read_any(path.read_bytes(), path.name)


# -- checking and installing ----------------------------------------------------------


def _renamed(bundle: Bundle, name: str) -> dict[str, bytes]:
    if name == bundle.name:
        return dict(bundle.files)
    y = _ruamel()
    data = y.load(bundle.files["agent.yaml"].decode("utf-8"))
    data["name"] = name
    buf = io.StringIO()
    y.dump(data, buf)
    return {**bundle.files, "agent.yaml": buf.getvalue().encode()}


def _write(folder: Path, files: dict[str, bytes]) -> None:
    for rel, data in files.items():
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def _plugin_of(folder: Path) -> str | None:
    marker = folder / PLUGIN_MARKER
    if marker.is_file():
        return marker.read_text(encoding="utf-8").strip() or "a plugin"
    return None


def _clean_rules(bundle: Bundle, name: str) -> tuple[list[dict[str, Any]], list[str]]:
    from fathom.core.agent_kit import _clean_rule

    rules, notes = [], []
    for r in bundle.approvals[:12]:
        clean, why = _clean_rule(r, name)
        if clean is not None:
            rules.append(clean)
        elif why:
            notes.append(why)
    return rules, notes


def check(home: Path, bundle: Bundle, name: str | None = None) -> dict[str, Any]:
    """What importing ``bundle`` (as ``name``) would add, and its problems.
    Raises SettingsError when it cannot load at all."""
    from fathom.core.agent_kit import _catalogue

    home = Path(home)
    name = (name or bundle.name).strip()
    if not NAME_RE.fullmatch(name):
        raise SettingsError(
            f"invalid agent name {name!r}: lowercase letters, digits and hyphens"
        )
    if name in ("orchestrator", "general-purpose"):
        raise SettingsError(f"the agent name {name!r} is reserved")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / name
        _write(folder, _renamed(bundle, name))
        try:
            spec = _load_agent(folder)
        except ValueError as e:
            raise SettingsError(f"the agent does not load: {e}") from None
    cat = _catalogue(home)
    warnings: list[str] = []
    for t in spec.tools:
        bare = t.rstrip("?")
        if bare.startswith("mcp:"):
            server = bare[4:].split("/", 1)[0]
            if server not in cat["mcp_servers"] and not t.endswith("?"):
                warnings.append(
                    f"it needs the MCP server {server!r}, which is not set up here; "
                    "it will not load until you add it"
                )
        elif (
            t.startswith("system:") and t != "system:*" and t[7:] not in cat["systems"]
        ):
            warnings.append(
                f"it names the system {t[7:]!r}, which is not registered here"
            )
        elif not (
            bare.startswith(("mcp:", "system:")) or t in cat["tools"] or t == "tools.py"
        ):
            warnings.append(f"it lists the unknown tool {t!r}")
    if spec.model and spec.model not in cat["models"]:
        warnings.append(
            f"its model {spec.model!r} is not a model profile here; it will use "
            f"the default ({cat['default_model']})"
        )
    existing = {a["name"]: a for a in list_agents(home)["agents"]}.get(name)
    conflict = None
    if existing is not None:
        conflict = existing.get("plugin") and "plugin" or existing["source"]
    rules, notes = _clean_rules(bundle, name)
    return {
        "name": name,
        "description": " ".join(spec.description.split()),
        "tools": list(spec.tools),
        "model": spec.model,
        "files": sorted(bundle.files),
        "has_code": bundle.has_code,
        "approvals": rules,
        "conflict": conflict,  # None | builtin | override | custom | plugin
        "conflict_plugin": existing.get("plugin") if existing else None,
        "warnings": warnings + notes,
    }


def install(
    home: Path,
    bundle: Bundle,
    *,
    name: str | None = None,
    replace: bool = False,
    allow_code: bool = False,
    with_approvals: bool = False,
) -> dict[str, Any]:
    """Add ``bundle`` to the first agents folder; returns :func:`check` plus
    the installed entry under ``agent`` and the rules added under ``rules``."""
    from fathom.core import settings as st
    from fathom.core.policy_edit import add_rules

    home = Path(home)
    info = check(home, bundle, name)
    name = str(info["name"])  # checked by check()
    if bundle.has_code and not allow_code:
        raise SettingsError(
            "this agent includes Python code (tools.py) that runs inside Fathom; "
            "import it only if you trust where it came from, and say so"
        )
    if info["conflict"] == "plugin":
        raise SettingsError(
            f"the agent {name!r} belongs to the {info['conflict_plugin']} plugin; "
            "import it under another name"
        )
    if info["conflict"] in ("custom", "override") and not existing_in_user_dir(
        home, name
    ):
        raise SettingsError(
            f"the agent {name!r} lives in another agents folder; change it there"
        )
    if info["conflict"] and not replace:
        what = "a built-in agent" if info["conflict"] == "builtin" else "an agent"
        raise SettingsError(
            f"{what} named {name!r} exists; choose replace, or import under another name"
        )
    files = _renamed(bundle, name)
    if info["model"] and any("model" in w and "profile" in w for w in info["warnings"]):
        y = _ruamel()
        data = y.load(files["agent.yaml"].decode("utf-8"))
        data.pop("model", None)
        buf = io.StringIO()
        y.dump(data, buf)
        files["agent.yaml"] = buf.getvalue().encode()
    with st._LOCK:
        user_dir = user_agents_dir(home, create=True)
        assert user_dir is not None
        user_dir.mkdir(parents=True, exist_ok=True)
        target = user_dir / name
        if target.is_symlink():
            raise SettingsError(f"{target} is a link; remove it by hand first")
        if target.exists() and info["conflict"] in (None, "builtin"):
            raise SettingsError(
                f"{target} exists but does not load; move it away first"
            )
        staging = Path(tempfile.mkdtemp(dir=user_dir, prefix=f".import-{name}-"))
        try:
            _write(staging, files)
            _load_agent_as(staging, name)
            old = None
            if target.exists():
                old = Path(tempfile.mkdtemp(dir=user_dir, prefix=f".old-{name}-"))
                target.rename(old / name)
            staging.rename(target)
            if old is not None:
                shutil.rmtree(old, ignore_errors=True)
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
    added = 0
    if with_approvals and info["approvals"]:
        add_rules(
            home,
            [{k: v for k, v in r.items() if k != "why"} for r in info["approvals"]],
        )
        added = len(info["approvals"])
    entry = {a["name"]: a for a in list_agents(home)["agents"]}.get(name)
    return {**info, "agent": entry, "rules": added}


def existing_in_user_dir(home: Path, name: str) -> bool:
    entry = {a["name"]: a for a in list_agents(home)["agents"]}.get(name)
    return bool(entry and entry["in_user_dir"])


def _load_agent_as(folder: Path, name: str) -> None:
    """Validate a staging folder as if it were named ``name``."""
    with tempfile.TemporaryDirectory() as tmp:
        probe = Path(tmp) / name
        shutil.copytree(folder, probe)
        try:
            _load_agent(probe)
        except ValueError as e:
            raise SettingsError(f"the agent does not load: {e}") from None


# -- export and duplicate ---------------------------------------------------------------


def agent_folder(home: Path, name: str) -> Path:
    """The folder agent ``name`` loads from (the last one wins, as in discovery)."""
    from fathom.core.config import load_config

    if not NAME_RE.fullmatch(name):
        raise SettingsError(f"invalid agent name {name!r}")
    home = Path(home)
    found = None
    for base in [builtin_agents_dir(), *_agent_dirs(home, load_config(home))]:
        folder = base / name
        if (folder / "agent.yaml").is_file():
            found = folder
    if found is None:
        raise SettingsError(f"no agent named {name!r}")
    return found


def _folder_files(folder: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder)
        if any(part in _SKIP_PARTS or part.startswith(".") for part in rel.parts):
            continue
        if p.is_file() and not p.is_symlink():
            files[rel.as_posix()] = p.read_bytes()
    _check_sizes(files)
    return files


def own_rules(home: Path, name: str) -> list[dict[str, Any]]:
    """The owner's approval rules that name agent ``name`` (without ids)."""
    from fathom.core.policy_edit import read_policy

    out = []
    for r in read_policy(home)["rules"]:
        if r.get("agent") == name:
            out.append({k: v for k, v in r.items() if k != "id" and v is not None})
    return out


def export_agent(
    home: Path,
    name: str,
    *,
    as_zip: bool | None = None,
    secrets: list[str] | None = None,
) -> tuple[str, bytes]:
    """``(filename, bytes)`` for agent ``name``: the one-file form when the
    folder holds only agent.yaml and prompt.md (unless ``as_zip``), else a
    zip of the folder. Refused when a file holds one of ``secrets``."""
    home = Path(home)
    folder = agent_folder(home, name)
    files = _folder_files(folder)
    for rel, data in files.items():
        text = data.decode("utf-8", errors="ignore")
        if any(s and s in text for s in secrets or []):
            raise SettingsError(
                f"{rel} holds a secret value; remove it before sharing the agent"
            )
    simple = set(files) <= {"agent.yaml", "prompt.md"}
    if as_zip or (as_zip is None and not simple):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for rel, data in files.items():
                zf.writestr(f"{name}/{rel}", data)
        return f"{name}.zip", buf.getvalue()
    if not simple:
        raise SettingsError(
            f"{name} has more files than agent.yaml and prompt.md; export it as a .zip"
        )
    data = yaml.safe_load(files["agent.yaml"].decode("utf-8")) or {}
    doc: dict[str, Any] = {"fathom_agent": 1}
    doc.update({k: data[k] for k in _AGENT_KEYS if k in data})
    doc["prompt"] = files.get("prompt.md", b"").decode("utf-8")
    rules = own_rules(home, name)
    if rules:
        doc["approvals"] = rules
    text = yaml.dump(
        doc, Dumper=_LiteralDumper, sort_keys=False, allow_unicode=True, width=100
    )
    return f"{name}.agent.yaml", text.encode()


class _LiteralDumper(yaml.SafeDumper):
    pass


def _str(dumper: yaml.SafeDumper, value: str) -> yaml.Node:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_LiteralDumper.add_representer(str, _str)


def copy_agent(
    home: Path, source: str, new: str, *, with_approvals: bool = True
) -> dict[str, Any]:
    """A new agent ``new`` made from ``source`` (any agent: built-in, yours or a
    plugin's; the copy is yours). Its approval rules are copied too."""
    from fathom.core.agent_kit import RESERVED, taken_names

    home = Path(home)
    if not NAME_RE.fullmatch(new) or new in RESERVED:
        raise SettingsError(
            f"invalid agent name {new!r}: lowercase letters, digits and hyphens"
        )
    if new in taken_names(home):
        raise SettingsError(f"an agent named {new!r} already exists")
    folder = agent_folder(home, source)
    bundle = Bundle(name=source, files=_folder_files(folder))
    if with_approvals:
        bundle.approvals = own_rules(home, source)
    return install(
        home, bundle, name=new, allow_code=True, with_approvals=with_approvals
    )
