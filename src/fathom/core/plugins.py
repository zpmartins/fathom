"""Plugins: ready-made agents and approval rules for a kind of work.

Fathom names no outside service (ADR-0018): its tools are the MCP servers the
owner adds under Settings → MCP servers. A plugin is a folder of data,
``resources/plugins/<name>/``, that puts such a server to work:

- ``plugin.yaml``: a title, a description, what it needs, its settings, any
  MCP servers and secrets of its own, the approval rules, and the agents it
  brings. ``{{setting}}`` placeholders are filled from the plugin's settings
  (a setting with ``kind: server`` names one of your MCP servers); a rule or
  agent tool that uses a setting left empty is left out;
- ``agents/<agent>.yaml``: an agent definition with its ``prompt``.

``enable`` writes the servers into ``mcp.json``, upserts the rules into
``approvals.yaml`` (comments kept), stores any secrets given in ``.env``,
installs the agents into your agents folder and records the plugin under
``plugins:`` in ``config.yaml``. ``disable`` takes all of that out again,
leaving secrets and anything you changed by hand. Everything a plugin does
can be seen and edited in the usual places (Settings → MCP servers,
Approvals, Agents) and needs no restart beyond what those changes need.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from fathom.core.config import load_config

MARKER = ".fathom-plugin"  # in an installed agent folder: which plugin put it there
_PLACEHOLDER_RE = re.compile(r"\{\{([a-z_][a-z0-9_]*)\}\}")
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
_SECRET_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


class PluginError(ValueError):
    pass


@dataclass
class Plugin:
    name: str
    title: str
    description: str
    homepage: str = ""
    needs: str = ""
    setup: str = ""
    settings: dict[str, dict[str, str]] = field(default_factory=dict)
    secrets: dict[str, dict[str, str]] = field(default_factory=dict)
    servers: dict[str, dict[str, Any]] = field(default_factory=dict)
    rules: list[dict[str, Any]] = field(default_factory=list)
    agents: list[str] = field(default_factory=list)
    folder: Path | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": " ".join(self.description.split()),
            "homepage": self.homepage,
            "needs": self.needs,
            "setup": self.setup.strip(),
            "settings": self.settings,
            "secrets": self.secrets,
            "servers": sorted(self.servers),
            "rules": self.rules,
            "agents": self.agents,
        }


def _root() -> Path:
    return Path(str(resources.files("fathom.resources") / "plugins"))


def _load(folder: Path) -> Plugin:
    data = yaml.safe_load((folder / "plugin.yaml").read_text(encoding="utf-8")) or {}
    p = Plugin(
        name=folder.name,
        title=str(data.get("title") or folder.name),
        description=str(data.get("description") or ""),
        homepage=str(data.get("homepage") or ""),
        needs=str(data.get("needs") or ""),
        setup=str(data.get("setup") or ""),
        settings={k: dict(v or {}) for k, v in (data.get("settings") or {}).items()},
        secrets={k: dict(v or {}) for k, v in (data.get("secrets") or {}).items()},
        servers=dict(data.get("servers") or {}),
        rules=list(data.get("rules") or []),
        agents=[str(a) for a in data.get("agents") or []],
        folder=folder,
    )
    for s in p.secrets:
        if not _SECRET_RE.match(s):
            raise PluginError(f"plugin {p.name}: bad secret name {s!r}")
    return p


def available() -> dict[str, Plugin]:
    root = _root()
    out: dict[str, Plugin] = {}
    if root.is_dir():
        for folder in sorted(root.iterdir()):
            if (folder / "plugin.yaml").is_file():
                out[folder.name] = _load(folder)
    return out


def get(name: str) -> Plugin:
    plugins = available()
    if name not in plugins:
        known = ", ".join(plugins) or "none"
        raise PluginError(f"no plugin named {name!r} (available: {known})")
    return plugins[name]


def enabled(home: Path) -> dict[str, dict[str, str]]:
    """Enabled plugins and their settings, from ``config.yaml``."""
    return {k: dict(v or {}) for k, v in load_config(Path(home)).plugins.items()}


def _fill(value: Any, settings: dict[str, str]) -> Any:
    if isinstance(value, str):
        return _PLACEHOLDER_RE.sub(lambda m: settings.get(m[1], ""), value)
    if isinstance(value, list):
        return [_fill(v, settings) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, settings) for k, v in value.items()}
    return value


def _uses_empty(value: Any, settings: dict[str, str]) -> bool:
    """Whether a placeholder in ``value`` names a setting left empty."""
    if isinstance(value, dict):
        return any(_uses_empty(v, settings) for v in value.values())
    return isinstance(value, str) and any(
        not settings.get(m[1]) for m in _PLACEHOLDER_RE.finditer(value)
    )


def _filled_rules(plugin: Plugin, settings: dict[str, str]) -> list[dict[str, Any]]:
    """The plugin's rules for these settings, each once."""
    out: list[dict[str, Any]] = []
    for r in plugin.rules:
        filled = _fill(dict(r), settings)
        if not _uses_empty(r, settings) and filled not in out:
            out.append(filled)
    return out


def _settings(
    plugin: Plugin, given: dict[str, str], servers: set[str]
) -> dict[str, str]:
    """The settings to save; ``servers`` are the MCP servers in ``mcp.json``."""
    unknown = set(given) - set(plugin.settings)
    if unknown:
        raise PluginError(f"{plugin.name} has no setting {min(unknown)!r}")
    out = {}
    for key, spec in plugin.settings.items():
        value = str(given.get(key) or spec.get("default") or "").strip()
        if not value and not spec.get("optional"):
            raise PluginError(f"{plugin.name} needs {key}: {spec.get('help', key)}")
        if any(c in value for c in "\n\r\0"):
            raise PluginError(f"{key} must be one line")
        if value and spec.get("kind") == "server" and value not in servers:
            raise PluginError(
                f"no MCP server named {value!r}: add it under Settings → MCP servers first"
            )
        out[key] = value
    return out


def _owned_servers(home: Path, skip: str | None = None) -> dict[str, str]:
    """Server name -> the enabled plugin that owns it."""
    owned: dict[str, str] = {}
    plugins = available()
    for name in enabled(home):
        if name != skip and name in plugins:
            for server in plugins[name].servers:
                owned[server] = name
    return owned


def _chosen_model(path: Path) -> str | None:
    """The ``model:`` of an installed agent.yaml, if any (errors: none)."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None
    model = data.get("model") if isinstance(data, dict) else None
    return model if isinstance(model, str) and model else None


def _agent_files(
    plugin: Plugin, agent: str, settings: dict[str, str] | None = None
) -> tuple[dict[str, Any], str]:
    assert plugin.folder is not None
    settings = settings or {}
    data = yaml.safe_load(
        (plugin.folder / "agents" / f"{agent}.yaml").read_text(encoding="utf-8")
    )
    tools = [t for t in data.get("tools") or [] if not _uses_empty(t, settings)]
    data["tools"] = list(dict.fromkeys(_fill(tools, settings)))
    data["description"] = _fill(str(data.get("description") or ""), settings)
    prompt = _fill(str(data.pop("prompt", "")), settings).strip() + "\n"
    data["name"] = agent
    data.setdefault("enabled", True)
    return data, prompt


def enable(
    home: Path,
    name: str,
    settings: dict[str, str] | None = None,
    secrets: dict[str, str] | None = None,
    replace: bool = False,
) -> dict[str, Any]:
    """Turn plugin ``name`` on (or update its settings). Returns what changed.

    A server or agent of the same name that the plugin did not put there is
    left alone and the plugin is refused, unless ``replace``."""
    from fathom.core.policy_edit import add_rules
    from fathom.core.secrets import set_secret
    from fathom.core.settings import (
        edit_config,
        mcp_server_names,
        save_mcp_server,
        user_agents_dir,
    )

    home = Path(home)
    plugin = get(name)
    present = set(mcp_server_names(home))
    values = _settings(plugin, settings or {}, present)
    secrets = {k: v for k, v in (secrets or {}).items() if v}
    unknown = set(secrets) - set(plugin.secrets)
    if unknown:
        raise PluginError(f"{name} has no secret {min(unknown)!r}")
    owned = _owned_servers(home, skip=name)
    before = enabled(home).get(name)
    mine = set(plugin.servers) if before is not None else set()
    for server in plugin.servers:
        if server in owned:
            raise PluginError(
                f"the {server!r} MCP server belongs to the {owned[server]} plugin; "
                "turn that one off first"
            )
        if server in present and server not in mine and not replace:
            raise PluginError(
                f"an MCP server named {server!r} already exists in mcp.json; "
                "remove it or choose replace"
            )
    agents_dir = user_agents_dir(home, create=True)
    assert agents_dir is not None
    for agent in plugin.agents:
        target = agents_dir / agent
        marker = target / MARKER
        theirs = marker.is_file() and marker.read_text(encoding="utf-8").strip() == name
        if target.exists() and not theirs and not replace:
            raise PluginError(
                f"an agent named {agent!r} already exists in {agents_dir}; "
                "remove it or choose replace"
            )

    for key, value in secrets.items():
        set_secret(home, key, value)
    for server, spec in plugin.servers.items():
        filled = _fill(spec, values)
        # an optional setting left empty drops its variable
        # and an optional secret that is not set drops the variable that uses it
        skip = {
            f"${{{n}}}"
            for n, spec in plugin.secrets.items()
            if spec.get("optional") and not _secret_set(home, n)
        }
        filled["env"] = {
            k: v for k, v in (filled.get("env") or {}).items() if v and v not in skip
        }
        save_mcp_server(home, server, filled, create=server not in present)
    rules = _filled_rules(plugin, values)
    if before is not None and before != values:
        _drop_rules(home, name, _filled_rules(plugin, before), keep=rules)
    add_rules(home, [dict(r) for r in rules])
    known_models = {n for n, p in load_config(home).models.items() if p.kind == "chat"}
    for agent in plugin.agents:
        data, prompt = _agent_files(plugin, agent, values)
        target = agents_dir / agent
        # Enabling again (new settings, an update) keeps the model the owner
        # chose for this agent, while that profile still exists.
        marker = target / MARKER
        ours = marker.is_file() and marker.read_text(encoding="utf-8").strip() == name
        chosen = _chosen_model(target / "agent.yaml") if ours else None
        if chosen and chosen in known_models:
            data["model"] = chosen
        target.mkdir(parents=True, exist_ok=True)
        (target / "agent.yaml").write_text(
            yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )
        (target / "prompt.md").write_text(prompt, encoding="utf-8")
        (target / MARKER).write_text(name + "\n", encoding="utf-8")

    def record(data: Any) -> None:
        from ruamel.yaml.comments import CommentedMap

        plugins = data.get("plugins")
        if not isinstance(plugins, dict):
            plugins = CommentedMap()
            data["plugins"] = plugins
        plugins[name] = dict(values)

    edit_config(home, record)
    missing = _missing(home, plugin)
    return {
        "name": name,
        "servers": sorted(plugin.servers),
        "agents": plugin.agents,
        "rules": len(rules),
        "missing_secrets": missing,
    }


def _missing(home: Path, plugin: Plugin) -> list[str]:
    return [
        n
        for n, spec in plugin.secrets.items()
        if not spec.get("optional") and not _secret_set(home, n)
    ]


def _secret_set(home: Path, name: str) -> bool:
    from fathom.core.secrets import Secrets

    return Secrets(home).is_set(name)


def _drop_rules(
    home: Path,
    name: str,
    rules: list[dict[str, Any]],
    keep: list[dict[str, Any]] | None = None,
) -> None:
    """Take plugin ``name``'s ``rules`` out of the policy, except the shipped
    defaults, those another enabled plugin wants too, and ``keep``."""
    from fathom.core.policy_edit import read_policy, save_policy

    policy = read_policy(home)
    plugins = available()
    shared = {_rule_key(r) for r in keep or []} | _default_rule_keys()
    for other, settings in enabled(home).items():
        if other != name and other in plugins:
            shared |= {_rule_key(r) for r in _filled_rules(plugins[other], settings)}
    gone = {_rule_key(r) for r in rules} - shared
    left = [
        {k: v for k, v in r.items() if k != "id"}
        for r in policy["rules"]
        if _rule_key(r) not in gone
    ]
    if len(left) != len(policy["rules"]):
        save_policy(home, policy["default"], left, policy["version"])


def disable(home: Path, name: str) -> dict[str, Any]:
    """Take plugin ``name`` out: its servers, its rules (those still as it
    wrote them), its agents (those it installed) and its config entry.
    Secrets stay in ``.env``."""
    from fathom.core.settings import (
        edit_config,
        mcp_server_names,
        remove_mcp_server,
        user_agents_dir,
    )

    home = Path(home)
    plugin = get(name)
    if name not in enabled(home):
        raise PluginError(f"the {name} plugin is not on")
    present = set(mcp_server_names(home))
    removed = [s for s in plugin.servers if s in present]
    for server in removed:
        remove_mcp_server(home, server)
    _drop_rules(home, name, _filled_rules(plugin, enabled(home)[name]))
    agents_dir = user_agents_dir(home)
    gone = []
    for agent in plugin.agents:
        target = (agents_dir / agent) if agents_dir else None
        marker = target / MARKER if target else None
        if (
            marker
            and marker.is_file()
            and marker.read_text(encoding="utf-8").strip() == name
        ):
            shutil.rmtree(target)  # type: ignore[arg-type]
            gone.append(agent)

    def drop(data: Any) -> None:
        plugins = data.get("plugins")
        if isinstance(plugins, dict):
            plugins.pop(name, None)
            if not plugins:
                del data["plugins"]

    edit_config(home, drop)
    return {"name": name, "servers": removed, "agents": gone}


def _default_rule_keys() -> set[tuple]:
    text = (
        resources.files("fathom.resources") / "defaults" / "approvals.yaml"
    ).read_text(encoding="utf-8")
    data = yaml.safe_load(text) or {}
    return {_rule_key(r) for r in data.get("rules") or [] if isinstance(r, dict)}


def _rule_key(r: dict[str, Any]) -> tuple:
    return (
        r.get("source") or None,
        r.get("tool") or None,
        r.get("agent") or None,
        r.get("decision") or "ask",
        r.get("when") or None,
    )


def status(home: Path) -> list[dict[str, Any]]:
    """Every available plugin, whether it is on, its settings and which of
    its secrets are missing."""
    on = enabled(home)
    out = []
    for name, plugin in available().items():
        item = plugin.to_json()
        item["enabled"] = name in on
        item["values"] = on.get(name, {})
        item["missing_secrets"] = _missing(home, plugin)
        out.append(item)
    return out
