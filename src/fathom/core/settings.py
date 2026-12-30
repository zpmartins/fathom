"""Edits behind the web UI's Settings screen: agents, routines, MCP servers.

Every change lands in the same files the CLI and the docs describe, so the
files stay the one source of truth:

- ``config.yaml``: routine schedules and on/off (``routines:``) and the agent
  folders (``orchestrator.agents_dirs``). Edited with ``ruamel.yaml`` so the
  owner's comments and layout survive; the result is validated before it is
  written, and a change that would make the config invalid is refused.
- ``<agents dir>/<name>/agent.yaml`` and ``prompt.md``: an agent. A built-in
  agent is never edited in place: customising one copies it to the first
  folder of ``orchestrator.agents_dirs``, which overrides the built-in, and
  "reset" removes that copy.
- ``<home>/routines/<name>.md``: a routine's prompt (same override rule).
- ``<home>/mcp.json``: MCP servers. Literal header values, and literal env
  values whose name looks like a credential, are never sent to the UI: they
  come back as ``None`` and a ``None`` on save keeps the stored value.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import tempfile
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from ruamel.yaml import YAML
from ruamel.yaml.scalarstring import LiteralScalarString

from fathom.core.config import (
    ConfigError,
    FathomConfig,
    _collect,
    _ensure_config,
    load_config,
)
from fathom.core.mcp_config import _NAME_RE as MCP_NAME_RE
from fathom.core.mcp_config import McpServerCfg
from fathom.core.registry import (
    _CORE_TOOL_MAP,
    NAME_RE,
    _load_agent,
    builtin_agents_dir,
    new_agent,
)
from fathom.core.routines import (
    ROUTINE_NAME_RE,
    builtin_routines_dir,
    discover_routines,
)

_LOCK = threading.RLock()
_SENSITIVE_KEY = re.compile(
    r"key|token|secret|passw|auth|credential|cookie|session", re.IGNORECASE
)

AGENT_TOOLS = sorted([*_CORE_TOOL_MAP, "files", "tools.py"])


class SettingsError(ValueError):
    """A settings change that cannot be made; the message is for the owner."""


# -- small file helpers ------------------------------------------------------------


def _atomic_write(path: Path, text: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        if mode is not None:
            os.chmod(tmp, mode)
        elif path.exists():
            os.chmod(tmp, path.stat().st_mode & 0o777)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _ruamel() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.width = 4096
    return y


# -- config.yaml ----------------------------------------------------------------------


def edit_config(home: Path, change: Callable[[Any], None]) -> FathomConfig:
    """Apply ``change`` to ``config.yaml`` (comments kept); refuse an invalid result."""
    with _LOCK:
        path = _ensure_config(Path(home))
        y = _ruamel()
        data = y.load(path.read_text(encoding="utf-8"))
        if data is None:
            data = y.load("{}\n")
        change(data)
        buf = io.StringIO()
        y.dump(data, buf)
        text = buf.getvalue()
        # Validate the new text exactly as load_config will read it.
        fd, tmp = tempfile.mkstemp(
            dir=path.parent, prefix=".config-check.", suffix=".yaml"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            cfg, errs = _collect(Path(tmp))
        finally:
            Path(tmp).unlink(missing_ok=True)
        if errs:
            raise SettingsError(errs[0].message)
        assert cfg is not None
        _atomic_write(path, text)
        return cfg


def _mapping(parent: Any, key: str) -> Any:
    from ruamel.yaml.comments import CommentedMap

    node = parent.get(key)
    if not isinstance(node, dict):
        node = CommentedMap()
        parent[key] = node
    return node


def user_agents_dir(home: Path, create: bool = False) -> Path | None:
    """The first ``orchestrator.agents_dirs`` folder (relative → Fathom home).

    With ``create``, add ``agents`` to the config when no folder is listed.
    """
    home = Path(home)
    cfg = load_config(home)
    if not cfg.orchestrator.agents_dirs:
        if not create:
            return None

        def add(data: Any) -> None:
            orch = _mapping(data, "orchestrator")
            orch["agents_dirs"] = ["agents"]

        cfg = edit_config(home, add)
    d = Path(cfg.orchestrator.agents_dirs[0])
    return d if d.is_absolute() else home / d


# -- models ------------------------------------------------------------------------------


def model_profiles(home: Path) -> list[dict[str, Any]]:
    from fathom.core.models import key_env_for
    from fathom.core.secrets import Secrets

    cfg = load_config(home)
    secrets = Secrets(home)
    uses = model_uses(home)
    out = []
    for name, p in sorted(cfg.models.items()):
        key = key_env_for(p)
        out.append(
            {
                "name": name,
                "provider": p.provider,
                "model": p.model,
                "kind": p.kind,
                "base_url": p.base_url,
                "api_key_env": p.api_key_env,
                "key_env": key,
                "key_set": secrets.is_set(key) if key else None,
                "default": name == cfg.orchestrator.model,
                "price": p.price.model_dump() if p.price else None,
                "cap": p.cap.model_dump() if p.cap else None,
                "used_by": uses.get(name, []),
            }
        )
    return out


PROVIDERS = ["openai-compatible", "openai", "anthropic"]
PROFILE_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_PROFILE_FIELDS = ("provider", "model", "base_url", "api_key_env", "kind")


def model_uses(home: Path) -> dict[str, list[str]]:
    """Profile name -> what uses it: ``default``, ``search``, ``agent <name>``.

    An agent with no ``model:`` uses the default and is not listed."""
    home = Path(home)
    cfg = load_config(home)
    uses: dict[str, list[str]] = {}
    uses.setdefault(cfg.orchestrator.model, []).append("default")
    if cfg.search.embedding_profile:
        uses.setdefault(cfg.search.embedding_profile, []).append("search")
    for a in list_agents(home)["agents"]:
        if a["model"]:
            uses.setdefault(a["model"], []).append(f"agent {a['name']}")
    return uses


def _clean_profile(fields: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in _PROFILE_FIELDS:
        v = fields.get(key)
        if isinstance(v, str):
            v = v.strip()
        if v in (None, ""):
            continue
        if not isinstance(v, str) or "\n" in v or len(v) > 500:
            raise SettingsError(f"{key}: give one line of text")
        out[key] = v
    if not out.get("provider"):
        raise SettingsError("provider: choose one")
    if not out.get("model"):
        raise SettingsError("model: give the provider's model name")
    if out.get("kind", "chat") not in ("chat", "embedding"):
        raise SettingsError("kind: chat or embedding")
    if out["provider"] == "openai-compatible" and not out.get("base_url"):
        raise SettingsError("base_url: an openai-compatible server needs its address")
    url = out.get("base_url")
    if url and not re.match(r"^https?://[^\s]+$", url):
        raise SettingsError("base_url: an http:// or https:// address")
    env = out.get("api_key_env")
    if env and not _ENV_NAME_RE.fullmatch(env):
        raise SettingsError(
            "api_key_env: the NAME of the variable holding the key (letters, "
            "digits, _), not the key itself; save the key under Keys"
        )
    if out.get("kind") == "chat":
        del out["kind"]  # chat is the default; keep the file short
    return out


def save_model_profile(
    home: Path, name: str, fields: dict[str, Any], create: bool = False
) -> list[dict[str, Any]]:
    """Add (``create``) or change ``models.<name>``; its price and cap are kept.

    A profile in use keeps the kind its users need: the default and agents
    need ``chat``, search needs ``embedding``."""
    home = Path(home)
    clean = _clean_profile(fields)
    kind = clean.get("kind", "chat")
    with _LOCK:
        if create and not PROFILE_NAME_RE.fullmatch(name):
            raise SettingsError(
                f"invalid profile name {name!r}: lowercase letters, digits, - and _"
            )
        uses = model_uses(home).get(name, [])
        wrong = [
            u
            for u in uses
            if (kind == "chat") == (u == "search")  # search needs embedding
        ]
        if wrong and not create:
            need = "embedding" if kind == "chat" else "chat"
            raise SettingsError(
                f"{name} is used by {', '.join(wrong)}, which needs a {need} "
                "model; choose another model there first"
            )

        def change(data: Any) -> None:
            from ruamel.yaml.comments import CommentedMap

            models = _mapping(data, "models")
            if create and name in models:
                raise SettingsError(f"a model profile named {name!r} already exists")
            if not create and name not in models:
                raise SettingsError(f"no model profile named {name!r}")
            old = models.get(name)
            if isinstance(old, CommentedMap):
                # edit in place: its comments, layout, price and cap stay
                for key in _PROFILE_FIELDS:
                    if key in clean:
                        old[key] = clean[key]
                    else:
                        old.pop(key, None)
                return
            entry = CommentedMap((k, v) for k, v in clean.items())
            for key in ("price", "cap"):
                if isinstance(old, dict) and key in old:
                    entry[key] = old[key]
            entry.fa.set_flow_style()
            models[name] = entry

        edit_config(home, change)
    return model_profiles(home)


def remove_model_profile(home: Path, name: str) -> list[dict[str, Any]]:
    """Delete ``models.<name>``; refused while anything uses it."""
    home = Path(home)
    with _LOCK:
        uses = model_uses(home).get(name, [])
        if uses:
            raise SettingsError(
                f"{name} is used by {', '.join(uses)}; choose another model there first"
            )

        def change(data: Any) -> None:
            models = data.get("models")
            if not isinstance(models, dict) or name not in models:
                raise SettingsError(f"no model profile named {name!r}")
            del models[name]

        edit_config(home, change)
    return model_profiles(home)


def set_default_model(home: Path, name: str) -> list[dict[str, Any]]:
    """Point ``orchestrator.model`` (the orchestrator and every agent with no
    model of its own) at chat profile ``name``."""
    home = Path(home)
    cfg = load_config(home)
    p = cfg.models.get(name)
    if p is None:
        raise SettingsError(f"no model profile named {name!r}")
    if p.kind != "chat":
        raise SettingsError(f"{name} is an embedding model; the default must chat")

    def change(data: Any) -> None:
        _mapping(data, "orchestrator")["model"] = name

    edit_config(home, change)
    return model_profiles(home)


def set_search_model(home: Path, name: str | None) -> None:
    """Point ``search.embedding_profile`` at embedding profile ``name``;
    ``None`` turns search by meaning off (search matches words only)."""
    home = Path(home)
    if name is not None:
        p = load_config(home).models.get(name)
        if p is None:
            raise SettingsError(f"no model profile named {name!r}")
        if p.kind != "embedding":
            raise SettingsError(
                f"{name} is a chat model; search needs an embedding one"
            )

    def change(data: Any) -> None:
        _mapping(data, "search")["embedding_profile"] = name

    edit_config(home, change)


# -- agents ---------------------------------------------------------------------------------


def _agent_dirs(home: Path, cfg: FathomConfig) -> list[Path]:
    dirs = []
    for d in cfg.orchestrator.agents_dirs:
        d = Path(d)
        dirs.append(d if d.is_absolute() else Path(home) / d)
    return dirs


def list_agents(home: Path) -> dict[str, Any]:
    """Every agent (disabled ones too), where it comes from, and load errors."""
    home = Path(home)
    cfg = load_config(home)
    builtin = builtin_agents_dir()
    found: dict[str, dict[str, Any]] = {}
    errors: list[dict[str, str]] = []
    builtin_names: set[str] = set()
    user_dir = user_agents_dir(home)
    for base in [builtin, *_agent_dirs(home, cfg)]:
        if not base.is_dir():
            continue
        for folder in sorted(p for p in base.iterdir() if p.is_dir()):
            if not (folder / "agent.yaml").is_file():
                continue
            try:
                spec = _load_agent(folder)
            except (ValueError, OSError) as e:
                errors.append({"name": folder.name, "error": str(e)})
                continue
            is_builtin = base == builtin
            if is_builtin:
                builtin_names.add(spec.name)
            found[spec.name] = {
                "name": spec.name,
                "description": spec.description.strip(),
                "model": spec.model,
                "enabled": spec.enabled,
                "tools": list(spec.tools),
                "skills": list(spec.skills),
                "mcp_expose": spec.mcp_expose,
                "prompt": spec.prompt,
                "source": "builtin"
                if is_builtin
                else ("override" if spec.name in builtin_names else "custom"),
                # Only agents in the first user folder are edited in place.
                "in_user_dir": user_dir is not None and folder.parent == user_dir,
                "has_tools_py": (folder / "tools.py").is_file(),
                # the plugin that installed it (Settings → Integrations), if any
                "plugin": _plugin_name(folder),
            }
    return {
        "agents": sorted(found.values(), key=lambda a: a["name"]),
        "errors": errors,
        "tools": AGENT_TOOLS,
        "default_model": cfg.orchestrator.model,
        "user_dir": str(user_dir) if user_dir else None,
    }


def _plugin_name(folder: Path) -> str | None:
    marker = folder / ".fathom-plugin"
    try:
        return marker.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _clean_tools(tools: list[str]) -> list[str]:
    out = []
    for t in tools:
        t = t.strip()
        if not t:
            continue
        if not (t in AGENT_TOOLS or t.startswith(("mcp:", "system:"))):
            raise SettingsError(
                f"unknown tool {t!r}: use one of {', '.join(AGENT_TOOLS)}, "
                "mcp:<server> or system:<name>"
            )
        if t not in out:
            out.append(t)
    return out


def _check_agent_model(cfg: FathomConfig, model: Any) -> None:
    """An agent's model must be a chat profile (or empty: the default)."""
    if not model:
        return
    if model not in cfg.models:
        raise SettingsError(f"unknown model profile {model!r}")
    if cfg.models[model].kind != "chat":
        raise SettingsError(f"{model} is an embedding model; agents need a chat model")


def save_agent(home: Path, name: str, changes: dict[str, Any]) -> dict[str, Any]:
    """Update agent ``name`` (copying a built-in to the user folder first)."""
    home = Path(home)
    if not NAME_RE.fullmatch(name):
        raise SettingsError(f"invalid agent name {name!r}")
    with _LOCK:
        cfg = load_config(home)
        _check_agent_model(cfg, changes.get("model"))
        user_dir = user_agents_dir(home, create=True)
        assert user_dir is not None
        target = user_dir / name
        if not (target / "agent.yaml").is_file():
            current = {a["name"]: a for a in list_agents(home)["agents"]}.get(name)
            if current is None:
                raise SettingsError(f"no agent named {name!r}")
            src = builtin_agents_dir() / name
            if current["source"] != "builtin" or not src.is_dir():
                raise SettingsError(
                    f"agent {name!r} lives outside {user_dir}; edit it there"
                )
            user_dir.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, target)
        _write_agent(target, changes)
    return _agent_entry(home, name)


def _write_agent(folder: Path, changes: dict[str, Any]) -> None:
    y = _ruamel()
    yaml_path = folder / "agent.yaml"
    prompt_path = folder / "prompt.md"
    old_yaml = yaml_path.read_text(encoding="utf-8")
    old_prompt = (
        prompt_path.read_text(encoding="utf-8") if prompt_path.exists() else None
    )
    data = y.load(old_yaml)
    for key in ("description", "enabled", "skills", "mcp_expose"):
        if key in changes and changes[key] is not None:
            data[key] = changes[key]
    desc = data.get("description")
    if isinstance(desc, str) and "\n" in desc.strip():
        # several lines stay several lines (a block), not one flattened line
        data["description"] = LiteralScalarString(desc.strip() + "\n")
    if "tools" in changes and changes["tools"] is not None:
        data["tools"] = _clean_tools(changes["tools"])
    if "model" in changes:
        if changes["model"]:
            data["model"] = changes["model"]
        elif "model" in data:
            del data["model"]
    buf = io.StringIO()
    y.dump(data, buf)
    _atomic_write(yaml_path, buf.getvalue())
    if changes.get("prompt") is not None:
        _atomic_write(prompt_path, changes["prompt"])
    try:
        _load_agent(folder)
    except ValueError as e:
        _atomic_write(yaml_path, old_yaml)
        if old_prompt is not None:
            _atomic_write(prompt_path, old_prompt)
        raise SettingsError(str(e)) from None


def _agent_entry(home: Path, name: str) -> dict[str, Any]:
    for a in list_agents(home)["agents"]:
        if a["name"] == name:
            return a
    raise SettingsError(f"agent {name!r} did not load")


def create_agent(home: Path, name: str, changes: dict[str, Any]) -> dict[str, Any]:
    home = Path(home)
    if not NAME_RE.fullmatch(name):
        raise SettingsError(
            f"invalid agent name {name!r}: lowercase letters, digits and hyphens"
        )
    with _LOCK:
        if name in {a["name"] for a in list_agents(home)["agents"]}:
            raise SettingsError(f"an agent named {name!r} already exists")
        _check_agent_model(load_config(home), changes.get("model"))
        user_dir = user_agents_dir(home, create=True)
        assert user_dir is not None
        user_dir.mkdir(parents=True, exist_ok=True)
        folder = new_agent(name, user_dir)
        try:
            _write_agent(folder, changes)
        except SettingsError:
            shutil.rmtree(folder, ignore_errors=True)
            raise
    return _agent_entry(home, name)


def remove_agent(home: Path, name: str) -> None:
    """Delete a custom agent, or reset an overridden built-in to the built-in."""
    home = Path(home)
    if not NAME_RE.fullmatch(name):
        raise SettingsError(f"invalid agent name {name!r}")
    with _LOCK:
        user_dir = user_agents_dir(home)
        folder = user_dir / name if user_dir else None
        if (
            folder is None
            or not (folder / "agent.yaml").is_file()
            or folder.is_symlink()
        ):
            raise SettingsError(f"agent {name!r} is not in your agents folder")
        shutil.rmtree(folder)
    # A later agent with this name must not start with the old one's limits.
    if name in load_config(home).budget.agents and name not in limited_agents(home):
        set_limits(home, {"monthly_tokens": None, "request_tokens": None}, name)


# -- routines ------------------------------------------------------------------------------


def _next_run(schedule: str | None) -> str | None:
    if not schedule:
        return None
    from fathom.core.cron import cron_trigger

    try:
        t = cron_trigger(schedule).get_next_fire_time(None, datetime.now().astimezone())
    except ValueError:
        return None
    return t.isoformat(timespec="minutes") if t else None


def _last_runs(home: Path) -> dict[str, dict[str, Any]]:
    from fathom.core.scheduler import LOG_FILE

    path = Path(home) / LOG_FILE
    last: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return last
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict) or not isinstance(item.get("routine"), str):
            continue
        # The latest run by its time, not by its place in the file (runs that
        # overlap finish, and are logged, out of order).
        prev = last.get(item["routine"])
        if prev is None or _run_time(item) >= _run_time(prev):
            last[item["routine"]] = item
    return last


def _run_time(item: dict[str, Any]) -> datetime:
    """A log line's ``at`` as an aware time (the earliest one when unreadable)."""
    try:
        at = datetime.fromisoformat(str(item.get("at")))
    except ValueError:
        return datetime.min.replace(tzinfo=UTC)
    return at if at.tzinfo is not None else at.astimezone()


def list_routines(home: Path) -> dict[str, Any]:
    home = Path(home)
    cfg = load_config(home)
    routines = discover_routines(home)
    builtin = {p.stem for p in builtin_routines_dir().glob("*.md")}
    last = _last_runs(home)
    out = []
    for name, r in routines.items():
        rc = cfg.routines.get(name)
        schedule = rc.schedule if rc else None
        enabled = rc.enabled if rc else True
        in_home = r.path.parent == home / "routines"
        out.append(
            {
                "name": name,
                "description": r.description,
                "prompt": r.prompt,
                "schedule": schedule,
                "enabled": enabled,
                "source": ("override" if name in builtin else "custom")
                if in_home
                else "builtin",
                "next_run": _next_run(schedule) if enabled else None,
                "last_run": last.get(name),
            }
        )
    missing = sorted(set(cfg.routines) - set(routines))
    return {"routines": out, "missing": missing}


def _routine_text(description: str, prompt: str) -> str:
    fm = yaml.safe_dump(
        {"description": " ".join(description.split())},
        allow_unicode=True,
        sort_keys=False,
        width=4096,
    )
    return f"---\n{fm}---\n{prompt.strip()}\n"


def save_routine(
    home: Path, name: str, changes: dict[str, Any], create: bool = False
) -> dict[str, Any]:
    """Set a routine's schedule / on-off (config.yaml) and its prompt (routines/)."""
    home = Path(home)
    if not ROUTINE_NAME_RE.fullmatch(name):
        raise SettingsError(
            f"invalid routine name {name!r}: lowercase letters, digits and hyphens"
        )
    with _LOCK:
        existing = discover_routines(home).get(name)
        if create and existing is not None:
            raise SettingsError(f"a routine named {name!r} already exists")
        if not create and existing is None:
            raise SettingsError(f"no routine named {name!r}")
        if create and not (changes.get("prompt") or "").strip():
            raise SettingsError("a routine needs a prompt")
        if "schedule" in changes or "enabled" in changes:

            def change(data: Any) -> None:
                routines = _mapping(data, "routines")
                entry = routines.get(name)
                if not isinstance(entry, dict):
                    from ruamel.yaml.comments import CommentedMap

                    entry = CommentedMap()
                    entry.fa.set_flow_style()
                    routines[name] = entry
                if "schedule" in changes:
                    sched = (changes["schedule"] or "").strip()
                    if sched:
                        entry["schedule"] = sched
                    elif "schedule" in entry:
                        del entry["schedule"]
                if "enabled" in changes and changes["enabled"] is not None:
                    if changes["enabled"]:
                        entry.pop("enabled", None)
                    else:
                        entry["enabled"] = False
                if not entry:
                    del routines[name]

            edit_config(home, change)
        prompt = changes.get("prompt")
        description = changes.get("description")
        if prompt is not None or description is not None:
            new_prompt = prompt if prompt is not None else existing.prompt  # type: ignore[union-attr]
            new_desc = (
                description
                if description is not None
                else (existing.description if existing else "")
            )
            if not new_prompt.strip():
                raise SettingsError("a routine needs a prompt")
            changed = existing is None or (
                new_prompt.strip() != existing.prompt
                or " ".join(new_desc.split()) != existing.description
            )
            if changed:
                _atomic_write(
                    home / "routines" / f"{name}.md",
                    _routine_text(new_desc, new_prompt),
                )
    for r in list_routines(home)["routines"]:
        if r["name"] == name:
            return r
    raise SettingsError(f"routine {name!r} did not load")


def remove_routine(home: Path, name: str) -> None:
    """Delete a custom routine (file and schedule), or reset a built-in's prompt."""
    home = Path(home)
    if not ROUTINE_NAME_RE.fullmatch(name):
        raise SettingsError(f"invalid routine name {name!r}")
    with _LOCK:
        path = home / "routines" / f"{name}.md"
        if not path.is_file() or path.is_symlink():
            raise SettingsError(f"routine {name!r} is not in your routines folder")
        is_builtin = (builtin_routines_dir() / f"{name}.md").is_file()
        path.unlink()
        if not is_builtin:

            def change(data: Any) -> None:
                routines = data.get("routines")
                if isinstance(routines, dict) and name in routines:
                    del routines[name]

            edit_config(home, change)


# -- MCP servers -------------------------------------------------------------------------


def _read_mcp(home: Path) -> dict[str, Any]:
    path = Path(home) / "mcp.json"
    if not path.exists():
        return {"mcpServers": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise SettingsError(
            f"mcp.json is not valid JSON (line {e.lineno}); fix it first"
        ) from None
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise SettingsError(
            "mcp.json must hold an object with mcpServers; fix it first"
        )
    data.setdefault("mcpServers", {})
    return data


_REF = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}")
_SCHEME_WORDS = re.compile(r"\b(?:Bearer|Basic|Token)\b", re.IGNORECASE)


def _hide(key: str, value: Any, always: bool) -> Any:
    """``value`` as the UI may see it: a literal credential becomes None.

    A value made only of ``${NAME}`` references (plus a scheme word such as
    ``Bearer``) holds no secret and is shown; any other literal is hidden for
    headers, and for env vars whose name looks like a credential.
    """
    if not isinstance(value, str):
        return value
    if _REF.search(value) and not _SCHEME_WORDS.sub("", _REF.sub("", value)).strip():
        return value
    if always or _SENSITIVE_KEY.search(key):
        return None
    return value


def list_mcp_servers(home: Path) -> dict[str, Any]:
    data = _read_mcp(home)
    out = []
    for name, raw in sorted(data["mcpServers"].items()):
        if not isinstance(raw, dict):
            continue
        env = {k: _hide(k, v, False) for k, v in (raw.get("env") or {}).items()}
        headers = {k: _hide(k, v, True) for k, v in (raw.get("headers") or {}).items()}
        error = None
        try:
            McpServerCfg.model_validate(raw)
        except Exception as e:  # noqa: BLE001 - shown next to the server
            error = str(e).splitlines()[-1] if str(e) else type(e).__name__
        out.append(
            {
                "name": name,
                "transport": raw.get("transport")
                or ("streamable_http" if raw.get("url") else "stdio"),
                "command": raw.get("command"),
                "args": list(raw.get("args") or []),
                "env": env,
                "cwd": raw.get("cwd"),
                "url": raw.get("url"),
                "headers": headers,
                "disabled": bool(raw.get("disabled", False)),
                "error": error,
            }
        )
    return {"servers": out}


def _merge_hidden(
    new: dict[str, Any], old: dict[str, Any], what: str
) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in (new or {}).items():
        k = str(k).strip()
        if not k:
            continue
        if v is None:
            if k not in (old or {}):
                raise SettingsError(f"{what} {k!r} has no stored value to keep")
            out[k] = old[k]
        else:
            out[k] = str(v)
    return out


def save_mcp_server(
    home: Path, name: str, server: dict[str, Any], create: bool = False
) -> dict[str, Any]:
    home = Path(home)
    if not MCP_NAME_RE.match(name):
        raise SettingsError(
            f"invalid server name {name!r}: lowercase letters, digits and hyphens"
        )
    with _LOCK:
        data = _read_mcp(home)
        servers = data["mcpServers"]
        if create and name in servers:
            raise SettingsError(f"an MCP server named {name!r} already exists")
        if not create and name not in servers:
            raise SettingsError(f"no MCP server named {name!r}")
        old = servers.get(name) or {}
        transport = server.get("transport") or "stdio"
        entry: dict[str, Any] = {}
        if transport == "stdio":
            entry["command"] = (server.get("command") or "").strip()
            args = [str(a) for a in server.get("args") or [] if str(a) != ""]
            if args:
                entry["args"] = args
            env = _merge_hidden(server.get("env") or {}, old.get("env") or {}, "env")
            if env:
                entry["env"] = env
            if (server.get("cwd") or "").strip():
                entry["cwd"] = server["cwd"].strip()
        else:
            entry["transport"] = transport
            entry["url"] = (server.get("url") or "").strip()
            headers = _merge_hidden(
                server.get("headers") or {}, old.get("headers") or {}, "header"
            )
            if headers:
                entry["headers"] = headers
        if server.get("disabled"):
            entry["disabled"] = True
        try:
            McpServerCfg.model_validate(entry)
        except Exception as e:  # noqa: BLE001
            msgs = getattr(e, "errors", list)()
            msg = "; ".join(m.get("msg", "") for m in msgs) or str(e)
            raise SettingsError(f"server {name!r}: {msg}") from None
        servers[name] = entry
        _atomic_write(home / "mcp.json", json.dumps(data, indent=2) + "\n")
    return next(s for s in list_mcp_servers(home)["servers"] if s["name"] == name)


def remove_mcp_server(home: Path, name: str) -> None:
    with _LOCK:
        data = _read_mcp(home)
        if name not in data["mcpServers"]:
            raise SettingsError(f"no MCP server named {name!r}")
        del data["mcpServers"][name]
        _atomic_write(Path(home) / "mcp.json", json.dumps(data, indent=2) + "\n")


def raw_mcp_server(home: Path, name: str) -> dict[str, Any]:
    """Server ``name`` as ``mcp.json`` holds it (values not hidden); {} if none."""
    raw = _read_mcp(Path(home))["mcpServers"].get(name)
    return dict(raw) if isinstance(raw, dict) else {}


def mcp_server_names(home: Path) -> list[str]:
    try:
        return sorted(_read_mcp(home)["mcpServers"])
    except (SettingsError, ConfigError):
        return []


# -- usage: prices and the monthly budget ---------------------------------------------


def set_budget(home: Path, monthly_usd: float | None, warn_at: float | None) -> None:
    """Set (or, with ``None``, remove) ``budget.monthly_usd``; ``warn_at`` too."""

    def change(data: Any) -> None:
        budget = _mapping(data, "budget")
        if monthly_usd is None:
            budget.pop("monthly_usd", None)
        else:
            budget["monthly_usd"] = monthly_usd
        if warn_at is not None:
            budget["warn_at"] = warn_at
        if not budget:
            del data["budget"]

    edit_config(home, change)


def set_cap(home: Path, profile: str, changes: dict[str, Any]) -> None:
    """Set ``models.<profile>.cap`` (F-052); a ``None`` value removes the key."""

    def change(data: Any) -> None:
        from ruamel.yaml.comments import CommentedMap

        models = data.get("models")
        if not isinstance(models, dict) or profile not in models:
            raise SettingsError(f"no model profile named {profile!r}")
        if models[profile].get("kind", "chat") != "chat":
            raise SettingsError("a search model is not counted, so it has no cap")
        old = models[profile].get("cap") or {}
        wanted = {k: v for k, v in {**old, **changes}.items() if v is not None}
        if not wanted:
            models[profile].pop("cap", None)
            return
        value = CommentedMap(wanted)
        value.fa.set_flow_style()
        models[profile]["cap"] = value

    edit_config(home, change)


def set_limits(home: Path, changes: dict[str, Any], agent: str | None = None) -> None:
    """Set token limits (F-052): ``budget.<key>``, or ``budget.agents.<agent>.<key>``
    with ``agent``. A ``None`` value removes the key, and empty parts go too."""
    if agent is not None and not NAME_RE.fullmatch(agent):
        raise SettingsError(f"invalid agent name {agent!r}")

    def change(data: Any) -> None:
        budget = _mapping(data, "budget")
        target = budget
        if agent is not None:
            target = _mapping(_mapping(budget, "agents"), agent)
        for key, value in changes.items():
            if value is None:
                target.pop(key, None)
            else:
                target[key] = value
        if agent is not None and not target:
            del budget["agents"][agent]
            if not budget["agents"]:
                del budget["agents"]
        if not budget:
            del data["budget"]

    edit_config(home, change)


def limited_agents(home: Path) -> list[str]:
    """Every agent a limit can name: the main one, the general one, and yours."""
    from fathom.core.factory import GENERAL_PURPOSE_SUBAGENT, ORCHESTRATOR

    names = [a["name"] for a in list_agents(home)["agents"]]
    return [ORCHESTRATOR, GENERAL_PURPOSE_SUBAGENT["name"], *names]


def set_backup(home: Path, changes: dict[str, Any]) -> None:
    """Set ``backup.<key>`` for each change; a ``None`` value removes the key."""

    def change(data: Any) -> None:
        backup = _mapping(data, "backup")
        for key, value in changes.items():
            if value is None:
                backup.pop(key, None)
            else:
                backup[key] = value
        if not backup:
            del data["backup"]

    edit_config(home, change)


def set_section(home: Path, section: str, changes: dict[str, Any]) -> None:
    """Set ``<section>.<key>`` for each change; ``None`` removes the key."""

    def change(data: Any) -> None:
        sec = _mapping(data, section)
        for key, value in changes.items():
            if value is None:
                sec.pop(key, None)
            else:
                sec[key] = value
        if not sec:
            del data[section]

    edit_config(home, change)


def set_mail_capture(home: Path, changes: dict[str, Any]) -> None:
    """Set ``mail_capture.<key>`` for each change; ``None`` removes the key."""

    def change(data: Any) -> None:
        from ruamel.yaml.comments import CommentedSeq

        mc = _mapping(data, "mail_capture")
        for key, value in changes.items():
            if value is None:
                mc.pop(key, None)
            elif isinstance(value, list):
                seq = CommentedSeq(value)
                seq.fa.set_flow_style()
                mc[key] = seq
            else:
                mc[key] = value
        if not mc:
            del data["mail_capture"]

    edit_config(home, change)


def set_price(home: Path, profile: str, price: dict[str, float] | None) -> None:
    """Set (or, with ``None``, remove) ``models.<profile>.price``."""

    def change(data: Any) -> None:
        from ruamel.yaml.comments import CommentedMap

        models = data.get("models")
        if not isinstance(models, dict) or profile not in models:
            raise SettingsError(f"no model profile named {profile!r}")
        entry = models[profile]
        if price is None:
            entry.pop("price", None)
            return
        value = CommentedMap((k, v) for k, v in price.items() if v is not None)
        value.fa.set_flow_style()
        entry["price"] = value

    edit_config(home, change)
