"""``fathom doctor``: is this home ready for a real run?

Every check here works without a model turn. By default nothing leaves the
computer: the checks read ``config.yaml``, ``mcp.json``, ``.env``, the vault and
the installed packages. With ``connect=True`` (``fathom doctor --connect``, the
owner's choice) it also asks each model provider whether the key is accepted
and the model id exists (``GET /v1/models/<id>``, which spends no tokens),
asks a local OpenAI-compatible server for its model list, and starts each MCP
server to list its tools (as Settings → MCP servers → **Test** does).

Each check gives a status (``ok``, ``warn``, ``fail`` or ``info``), a line of
detail and, when something is wrong, the fix in one line. ``fail`` means a real
run would stop there; ``warn`` means it would run, but not as intended.
"""

from __future__ import annotations

import contextlib
import importlib.util
import os
import re
import shutil
import sqlite3
import stat
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlsplit

import httpx

from fathom.core.config import FathomConfig, ModelProfile, check_config, load_config
from fathom.core.models import is_local, key_env_for
from fathom.core.secrets import Secrets

Status = Literal["ok", "warn", "fail", "info"]
STATUSES: tuple[Status, ...] = ("fail", "warn", "ok", "info")
CONNECT_TIMEOUT_S = 15.0

# The LangChain package each provider needs (``init_chat_model``).
PROVIDER_PACKAGES = {
    "anthropic": "langchain_anthropic",
    "openai": "langchain_openai",
    "openai-compatible": "langchain_openai",
    "google_genai": "langchain_google_genai",
    "google_vertexai": "langchain_google_vertexai",
    "bedrock": "langchain_aws",
    "bedrock_converse": "langchain_aws",
    "mistralai": "langchain_mistralai",
    "ollama": "langchain_ollama",
    "groq": "langchain_groq",
}
# Where ``--connect`` asks whether a model id exists (no tokens are spent).
PROVIDER_API = {
    "anthropic": "https://api.anthropic.com/v1",
    "openai": "https://api.openai.com/v1",
}
SETUP_FIX = (
    "fathom setup (or Settings → Keys & models → Set up a model): any "
    "OpenAI-compatible server, Anthropic, OpenAI or a local model"
)


SEARCH_SETUP = "fathom setup --search"


def _setup_command(cfg: FathomConfig, name: str) -> str:
    """How to change profile ``name`` and no other: plain ``fathom setup``
    changes the default model."""
    if name == cfg.orchestrator.model:
        return "fathom setup"
    if name == cfg.search.embedding_profile:
        return SEARCH_SETUP
    profile = cfg.models.get(name)
    if profile is not None and profile.kind != "chat":
        return f"Settings → Keys & models → {name} → Edit"
    return f"fathom setup --name {name} --no-default"


@dataclass
class Check:
    id: str
    group: str
    title: str
    status: Status
    detail: str = ""
    fix: str = ""

    def as_json(self) -> dict[str, str]:
        return asdict(self)


def summary(checks: list[Check]) -> dict[str, Any]:
    """Counts per status, and ``ready``: no check failed."""
    counts = {s: sum(1 for c in checks if c.status == s) for s in STATUSES}
    dummy = any(c.id == "dummy" for c in checks)
    return {**counts, "ready": counts["fail"] == 0, "dummy": dummy}


# -- helpers ------------------------------------------------------------------


def _shown_url(url: str | None) -> str:
    """``url`` without a query, fragment or user part (they can hold tokens)."""
    parts = urlsplit(url or "")
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}{parts.path}" if parts.scheme else (url or "")


def _used_profiles(cfg: FathomConfig, agent_models: dict[str, str]) -> dict[str, str]:
    """Chat profiles a run would use: ``{profile: who uses it}``."""
    used: dict[str, list[str]] = {cfg.orchestrator.model: ["default model"]}
    for agent, profile in sorted(agent_models.items()):
        used.setdefault(profile, []).append(f"agent {agent}")
    return {p: ", ".join(who) for p, who in used.items()}


def _agents(cfg: FathomConfig, home: Path) -> tuple[dict[str, str], list[str]]:
    """``({agent: model profile}, [load errors])`` of every enabled agent."""
    from fathom.core.factory import agent_search_path
    from fathom.core.registry import discover_agents

    result = discover_agents(agent_search_path(cfg, home))
    models = {a.name: a.model for a in result.agents if a.model}
    errors = [f"{p.name}: {msg}" for p, msg in result.errors]
    return models, errors


@contextlib.contextmanager
def open_hub(home: Path, cfg: FathomConfig) -> Iterator[Any]:
    """An MCP hub over ``home/mcp.json`` that masks what a session's hub masks
    and records each server's tools (as **Test** does); closed on the way out."""
    from fathom.core.mcp_config import load_mcp_config
    from fathom.core.mcp_hub import McpHub
    from fathom.core.mcp_tools import recorder
    from fathom.core.session import hub_secret_names
    from fathom.core.systems import load_systems
    from fathom.core.vault import Vault

    try:
        systems = load_systems(Vault(cfg.vault))[0]
    except Exception:  # noqa: BLE001 - no vault yet: model keys still masked
        systems = {}
    hub = McpHub(
        load_mcp_config(home),
        Secrets(home),
        timeout_s=cfg.mcp_timeout_s,
        extra_secret_names=hub_secret_names(cfg, systems),
        on_tools=recorder(home),
    )
    try:
        yield hub
    finally:
        hub.close()


# -- the checks ---------------------------------------------------------------


def _setup(home: Path) -> tuple[list[Check], FathomConfig | None]:
    out: list[Check] = []
    v = sys.version_info
    out.append(
        Check("python", "Setup", "Python", "ok", f"{v.major}.{v.minor}.{v.micro}")
        if v >= (3, 11)
        else Check(
            "python",
            "Setup",
            "Python",
            "fail",
            f"{v.major}.{v.minor} is too old",
            "Install Python 3.11 or newer, then uv sync",
        )
    )
    git = shutil.which("git")
    out.append(
        Check("git", "Setup", "git", "ok", "installed")
        if git
        else Check(
            "git",
            "Setup",
            "git",
            "fail",
            "git is not on the PATH; the vault is a git repository",
            "Install git (on a Mac: xcode-select --install)",
        )
    )
    if not home.is_dir():
        out.append(
            Check(
                "home",
                "Setup",
                "Fathom home",
                "fail",
                f"{home} does not exist",
                "fathom init --vault ~/Knowledge",
            )
        )
        return out, None
    mode = stat.S_IMODE(home.stat().st_mode)
    out.append(
        Check("home", "Setup", "Fathom home", "ok", f"{home} (private)")
        if mode & 0o077 == 0
        else Check(
            "home",
            "Setup",
            "Fathom home",
            "warn",
            f"{home} can be read by other users (mode {mode:o}); it holds your keys",
            f"chmod 700 {home}",
        )
    )
    errors = check_config(home)
    if errors:
        out.append(
            Check(
                "config",
                "Setup",
                "config.yaml and mcp.json",
                "fail",
                "; ".join(str(e) for e in errors[:3])
                + (f" (and {len(errors) - 3} more)" if len(errors) > 3 else ""),
                "Fix the lines named, then fathom config check",
            )
        )
        return out, None
    cfg = load_config(home)
    out.append(Check("config", "Setup", "config.yaml and mcp.json", "ok", "valid"))
    vault = cfg.vault
    if not vault.is_dir() or not (vault / ".git").exists():
        out.append(
            Check(
                "vault",
                "Setup",
                "Vault",
                "fail",
                f"{vault} is not a Fathom vault yet",
                f"fathom init --vault {vault}",
            )
        )
    elif not (vault / "wiki").is_dir():
        out.append(
            Check(
                "vault",
                "Setup",
                "Vault",
                "warn",
                f"{vault} is a git repository with no wiki/ folder",
                f"fathom init --vault {vault} (keeps what is there)",
            )
        )
    else:
        pages = sum(1 for _ in (vault / "wiki").rglob("*.md"))
        out.append(Check("vault", "Setup", "Vault", "ok", f"{vault}, {pages} pages"))
    path = home / "approvals.yaml"
    if path.exists():
        from fathom.core.policy import load_policy

        try:
            policy = load_policy(path)
            out.append(
                Check(
                    "approvals",
                    "Setup",
                    "Approval rules",
                    "ok",
                    f"{len(policy.rules)} rules, default {policy.default}",
                )
            )
        except Exception as exc:  # noqa: BLE001 - reported, never raised
            out.append(
                Check(
                    "approvals",
                    "Setup",
                    "Approval rules",
                    "fail",
                    str(exc),
                    "Fix approvals.yaml (Settings → Approvals shows the line)",
                )
            )
    else:
        out.append(
            Check(
                "approvals",
                "Setup",
                "Approval rules",
                "info",
                "no approvals.yaml yet: the built-in rules apply",
            )
        )
    return out, cfg


def _models(
    cfg: FathomConfig, secrets: Secrets, agent_models: dict[str, str]
) -> list[Check]:
    from fathom.core.model_setup import never_chosen

    out: list[Check] = []
    used = _used_profiles(cfg, agent_models)
    for name, who in used.items():
        cid = f"model:{name}"
        title = f"Model {name}"
        profile = cfg.models.get(name)
        if profile is None:
            out.append(
                Check(
                    cid,
                    "Models",
                    title,
                    "fail",
                    f"no model profile named {name} (used by {who})",
                    "Add it under models: in config.yaml, or pick another "
                    "in Settings → Agents → Model",
                )
            )
            continue
        if not profile.model.strip() or never_chosen(name, profile, secrets):
            out.append(
                Check(
                    cid,
                    "Models",
                    title,
                    "fail",
                    f"no model chosen yet (used by {who})",
                    SETUP_FIX
                    if name == cfg.orchestrator.model
                    else _setup_command(cfg, name),
                )
            )
            continue
        if profile.kind != "chat":
            out.append(
                Check(
                    cid,
                    "Models",
                    title,
                    "fail",
                    f"{name} is an embedding profile, but {who} needs a chat model",
                    "Pick a chat profile",
                )
            )
            continue
        package = PROVIDER_PACKAGES.get(profile.provider)
        if package and importlib.util.find_spec(package) is None:
            out.append(
                Check(
                    cid,
                    "Models",
                    title,
                    "fail",
                    f"provider {profile.provider} needs the {package} package",
                    f"uv add {package.replace('_', '-')}",
                )
            )
            continue
        env = key_env_for(profile)
        detail = f"{profile.provider}:{profile.model}, used by {who}"
        if env and not secrets.is_set(env):
            if profile.provider == "openai-compatible" and is_local(profile.base_url):
                out.append(
                    Check(cid, "Models", title, "ok", f"{detail} (local, no key)")
                )
            else:
                out.append(
                    Check(
                        cid,
                        "Models",
                        title,
                        "fail",
                        f"{detail}; its key {env} is not set",
                        f"fathom secret set {env} (or {_setup_command(cfg, name)}, "
                        "to use another model)",
                    )
                )
            continue
        if env is None and profile.provider not in ("openai-compatible",):
            out.append(
                Check(
                    cid,
                    "Models",
                    title,
                    "info",
                    f"{detail}; no key variable named, the provider's own "
                    "environment is used",
                )
            )
            continue
        out.append(Check(cid, "Models", title, "ok", detail))
    unused = sorted(set(cfg.models) - set(used) - {cfg.search.embedding_profile})
    if unused:
        out.append(
            Check(
                "model:unused",
                "Models",
                "Other profiles",
                "info",
                f"not used by any agent: {', '.join(unused)}",
            )
        )
    out.append(_embedding(cfg, secrets))
    out.append(_budget(cfg, used))
    out.append(_request_limit(cfg))
    return out


def _embedding(cfg: FathomConfig, secrets: Secrets) -> Check:
    name = cfg.search.embedding_profile
    title = "Search embeddings"
    if name is None:
        return Check(
            "embedding",
            "Models",
            title,
            "info",
            "off: search matches words only (to search by meaning: fathom setup --search)",
        )
    profile = cfg.models.get(name)
    if profile is None:
        return Check(
            "embedding",
            "Models",
            title,
            "fail",
            f"search.embedding_profile names {name}, which is not a profile",
            SEARCH_SETUP,
        )
    if profile.kind != "embedding":
        return Check(
            "embedding",
            "Models",
            title,
            "fail",
            f"{name} is a chat profile; set kind: embedding or pick another",
            SEARCH_SETUP,
        )
    env = key_env_for(profile)
    if env and not secrets.is_set(env) and not is_local(profile.base_url):
        return Check(
            "embedding",
            "Models",
            title,
            "fail",
            f"{profile.provider}:{profile.model}; its key {env} is not set",
            f"fathom secret set {env} (or {SEARCH_SETUP}, to use another model)",
        )
    where = (
        f" on {_shown_url(profile.base_url)}; when that server is down, search falls back "
        "to words only"
        if is_local(profile.base_url) and profile.base_url
        else ""
    )
    return Check(
        "embedding", "Models", title, "ok", f"{profile.provider}:{profile.model}{where}"
    )


def _request_limit(cfg: FathomConfig) -> Check:
    cap = cfg.budget.request_tokens
    if cap is None:
        return Check(
            "request-limit",
            "Models",
            "Tokens per request",
            "info",
            "no limit: a request that goes in circles stops only at a monthly "
            "limit (Settings → Usage → One request)",
        )
    return Check(
        "request-limit", "Models", "Tokens per request", "ok", f"asks at {cap:,}"
    )


def _budget(cfg: FathomConfig, used: dict[str, str]) -> Check:
    cap = cfg.budget.monthly_usd
    unpriced = sorted(
        n for n in used if (p := cfg.models.get(n)) is not None and p.price is None
    )
    if cap is None:
        return Check(
            "budget",
            "Models",
            "Monthly budget",
            "warn",
            "no monthly cap: a runaway routine could spend without limit",
            "Settings → Usage → Monthly budget (and a price for each model)",
        )
    if unpriced:
        return Check(
            "budget",
            "Models",
            "Monthly budget",
            "warn",
            f"cap ${cap:g}, but {', '.join(unpriced)} have no price, so their "
            "calls count as free",
            "Settings → Usage → set a price for each model",
        )
    return Check("budget", "Models", "Monthly budget", "ok", f"cap ${cap:g} a month")


def _tools(home: Path, cfg: FathomConfig, secrets: Secrets) -> list[Check]:
    from fathom.core.mcp_config import load_mcp_config, referenced_secret_names
    from fathom.core.mcp_tools import listed_at

    out: list[Check] = []
    servers = load_mcp_config(home)
    if not servers:
        out.append(
            Check(
                "mcp",
                "Tools",
                "MCP servers",
                "info",
                "none configured (Settings → MCP servers adds the ones for "
                "your mail, calendar, chat and issues)",
            )
        )
    for name, server in sorted(servers.items()):
        cid = f"mcp:{name}"
        title = f"MCP server {name}"
        missing = sorted(
            n for n in referenced_secret_names({name: server}) if not secrets.is_set(n)
        )
        if missing:
            out.append(
                Check(
                    cid,
                    "Tools",
                    title,
                    "fail",
                    f"secret {', '.join(missing)} not set",
                    f"fathom secret set {missing[0]}",
                )
            )
            continue
        if server.transport == "stdio":
            command = server.command or ""
            if not (shutil.which(command) or Path(command).expanduser().is_file()):
                out.append(
                    Check(
                        cid,
                        "Tools",
                        title,
                        "fail",
                        f"command {command} is not on the PATH",
                        "Install it (npx needs Node.js 22), or fix mcp.json",
                    )
                )
                continue
            detail = f"starts with {command}"
        else:
            detail = f"{server.transport} at {_shown_url(server.url)}"
        if listed_at(home, name) is None:
            out.append(
                Check(
                    cid,
                    "Tools",
                    title,
                    "info",
                    f"{detail}; never started, so its tools are not recorded and "
                    "every one asks",
                    "Settings → MCP servers → Test (or fathom doctor --connect)",
                )
            )
        else:
            out.append(Check(cid, "Tools", title, "ok", detail))
    from fathom.core import plugins

    for name in sorted(cfg.plugins):
        try:
            plugin = plugins.get(name)
        except Exception as exc:  # noqa: BLE001 - reported, never raised
            out.append(
                Check(
                    f"plugin:{name}",
                    "Tools",
                    f"Integration {name}",
                    "fail",
                    str(exc),
                    f"fathom plugins disable {name}",
                )
            )
            continue
        missing = plugins._missing(home, plugin)
        out.append(
            Check(
                f"plugin:{name}",
                "Tools",
                f"Integration {name}",
                "fail",
                f"secret {', '.join(missing)} not set",
                f"fathom secret set {missing[0]}",
            )
            if missing
            else Check(f"plugin:{name}", "Tools", f"Integration {name}", "ok", "on")
        )
    return out


def _running(home: Path, cfg: FathomConfig) -> list[Check]:
    from fathom.core.routines import discover_routines

    out: list[Check] = []
    static = Path(__file__).resolve().parent.parent / "web" / "static" / "index.html"
    out.append(
        Check("web-build", "Running", "Web UI build", "ok", "built")
        if static.is_file()
        else Check(
            "web-build",
            "Running",
            "Web UI build",
            "warn",
            "the web app is not built; fathom serve runs routines only",
            "cd web && npm ci && npm run build",
        )
    )
    from fathom.web.local_only import listen_address_ok

    host = cfg.web.host
    out.append(
        Check(
            "web-host",
            "Running",
            "Web address",
            "ok",
            f"{host}:{cfg.web.port}, this computer only",
        )
        if listen_address_ok(host)
        else Check(
            "web-host",
            "Running",
            "Web address",
            "fail",
            f"web.host is {host}: fathom serve refuses it, because Fathom "
            "answers only the computer it runs on",
            "Set web.host: 127.0.0.1 in config.yaml",
        )
    )
    out.extend(_mail_capture(home, cfg))
    known = discover_routines(home)
    unknown = sorted(set(cfg.routines) - set(known))
    scheduled = sorted(
        n for n, r in cfg.routines.items() if r.enabled and r.schedule and n in known
    )
    zone = os.environ.get("TZ") or time.strftime("%Z")
    if unknown:
        out.append(
            Check(
                "routines",
                "Running",
                "Routines",
                "warn",
                f"config.yaml schedules {', '.join(unknown)}, which no routine file "
                "defines",
                "fathom routines list shows the names",
            )
        )
    else:
        out.append(
            Check(
                "routines",
                "Running",
                "Routines",
                "ok" if scheduled else "info",
                (
                    f"{len(scheduled)} on a timer ({', '.join(scheduled)}), "
                    f"times in {zone}"
                    if scheduled
                    else "none on a timer (Settings → Schedules)"
                ),
            )
        )
    out.extend(_workflow_schedules(home))
    try:
        import sqlite_vec

        conn = sqlite3.connect(":memory:")
        try:
            conn.enable_load_extension(True)
            sqlite_vec.load(conn)
        finally:
            conn.close()
        out.append(Check("sqlite-vec", "Running", "Vector search", "ok", "loads"))
    except Exception as exc:  # noqa: BLE001 - reported, never raised
        out.append(
            Check(
                "sqlite-vec",
                "Running",
                "Vector search",
                "warn",
                f"sqlite-vec does not load ({type(exc).__name__}); search uses "
                "words only",
                "Use a Python whose sqlite3 allows extensions (uv's does)",
            )
        )
    out.append(_monitoring(cfg, Secrets(home)))
    out.append(_service_check())
    return out


def _monitoring(cfg: FathomConfig, secrets: Secrets) -> Check:
    """Monitoring in LangSmith (F-051): off, or where runs go."""
    from fathom.core import dummy, tracing

    t = cfg.tracing
    cid, title = "monitoring", "Monitoring"
    if not t.enabled:
        return Check(cid, "Running", title, "info", "off: agent runs are sent nowhere")
    if dummy.enabled():
        return Check(cid, "Running", title, "info", "on, but not in dummy mode")
    if why := tracing.problem(t, secrets):
        return Check(
            cid,
            "Running",
            title,
            "warn",
            f"on, but {why}, so nothing is sent",
            f"fathom secret set {t.api_key_env}, or fathom monitoring off",
        )
    what = "with their text" if t.content else "steps only, no text"
    return Check(
        cid,
        "Running",
        title,
        "ok",
        f"on: agent runs go to {t.endpoint}, project {t.project} ({what})",
    )


def _monitoring_connects(
    cfg: FathomConfig, secrets: Secrets, client: httpx.Client
) -> list[Check]:
    from fathom.core import tracing

    t = cfg.tracing
    if not t.enabled or tracing.problem(t, secrets):
        return []  # off, or reported by the check above
    cid, title = "connect:monitoring", "Monitoring answers"
    try:
        detail = tracing.check_connection(t, secrets, client)
    except tracing.TracingError as e:
        return [
            Check(
                cid,
                "Connections",
                title,
                "warn",
                str(e),
                "Settings → Monitoring (runs go on without it)",
            )
        ]
    return [Check(cid, "Connections", title, "ok", detail)]


def _service_check() -> Check:
    """Is ``fathom serve`` installed as a login service (F-035)?"""
    from fathom.core import service

    title = "Login service"
    if os.environ.get("FATHOM_VAULT"):  # the Docker image: compose restarts it
        return Check("service", "Running", title, "info", "not used in Docker")
    try:
        s = service.status()
    except Exception as exc:  # noqa: BLE001 - reported, never raised
        return Check("service", "Running", title, "info", f"not checked ({exc})")
    if s.system is None:
        return Check("service", "Running", title, "info", "not supported here")
    if not s.installed:
        return Check(
            "service",
            "Running",
            title,
            "info",
            "not installed: Fathom runs only while fathom serve is open",
            "fathom service install runs it at login and restarts it if it crashes",
        )
    if s.running:
        return Check("service", "Running", title, "ok", f"{s.system}: running")
    return Check(
        "service",
        "Running",
        title,
        "warn",
        f"{s.system}: installed but {s.detail}",
        "fathom service logs shows why; fathom service restart starts it",
    )


# -- --connect ------------------------------------------------------------------


def _key_source(secrets: Secrets, env: str | None) -> str:
    """Where the key came from: Fathom's .env or the shell's environment."""
    if env and env in secrets.env_items():
        return "from ~/.fathom/.env"
    return "from your shell"


def _provider_error(r: httpx.Response, key: str | None) -> str:
    """The provider's own error message, short, with the key masked."""
    try:
        data = r.json()
        err = data.get("error") if isinstance(data, dict) else None
        msg = err.get("message") if isinstance(err, dict) else err
        text = str(msg or r.reason_phrase or "")
    except ValueError:
        text = r.reason_phrase or ""
    if key:
        text = text.replace(key, "***")
    text = " ".join(text.split())
    return text[:160] or "no detail"


def _probe_model(
    name: str,
    profile: ModelProfile,
    secrets: Secrets,
    client: httpx.Client,
    setup: str = "fathom setup",
) -> Check:
    """Ask the provider whether the key works and the model id exists."""
    cid, title = f"connect:{name}", f"Model {name} answers"
    env = key_env_for(profile)
    key = secrets.get(env) if env else None
    if profile.provider == "openai-compatible" or (
        profile.provider == "openai" and profile.base_url
    ):
        base = (profile.base_url or "").rstrip("/")
        shown = _shown_url(base)
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            r = client.get(f"{base}/models", headers=headers)
        except httpx.HTTPError as exc:
            return Check(
                cid,
                "Connections",
                title,
                "fail",
                f"cannot reach {shown} ({type(exc).__name__})",
                "Start the server (for Ollama: ollama serve)"
                if is_local(base)
                else "Check the address, the network or the proxy",
            )
        if r.status_code in (401, 403):
            return Check(
                cid,
                "Connections",
                title,
                "fail",
                f"{shown} refused the key",
                f"fathom secret set {env}" if env else f"Add its key: {setup}",
            )
        try:
            ids = {str(m.get("id")) for m in r.json().get("data", [])}
        except ValueError:
            ids = set()
        # Ollama lists a model pulled without a tag as "<name>:latest"
        wanted = {profile.model}
        if ":" not in profile.model:
            wanted.add(f"{profile.model}:latest")
        if r.is_success and wanted & ids:
            return Check(cid, "Connections", title, "ok", f"{profile.model} on {shown}")
        if r.is_success and ids:
            return Check(
                cid,
                "Connections",
                title,
                "fail",
                f"{shown} has no model {profile.model}",
                f"Pull it (ollama pull {profile.model}) or fix the profile"
                if is_local(base)
                else f"Pick one it has: {setup}",
            )
        return Check(
            cid,
            "Connections",
            title,
            "warn",
            f"{shown} answered {r.status_code}; the model list could not be read",
        )
    api = PROVIDER_API.get(profile.provider)
    if api is None or profile.base_url:
        what = (
            f"a custom base URL ({_shown_url(profile.base_url)})"
            if api is not None
            else f"provider {profile.provider}"
        )
        return Check(
            cid,
            "Connections",
            title,
            "info",
            f"{what} is not checked; the first turn will tell",
        )
    if not key:
        return Check(
            cid,
            "Connections",
            title,
            "fail",
            f"{env} is not set",
            f"fathom secret set {env}",
        )
    headers = (
        {"x-api-key": key, "anthropic-version": "2023-06-01"}
        if profile.provider == "anthropic"
        else {"Authorization": f"Bearer {key}"}
    )
    url = f"{api}/models/{quote(profile.model, safe='')}"
    try:
        r = client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        return Check(
            cid,
            "Connections",
            title,
            "fail",
            f"cannot reach {profile.provider} ({type(exc).__name__})",
            "Check the network or proxy",
        )
    if r.status_code in (401, 403):
        return Check(
            cid,
            "Connections",
            title,
            "fail",
            f"{profile.provider} refused the key in {env} ({_key_source(secrets, env)})"
            f": {r.status_code} {_provider_error(r, key)}",
            f"fathom secret set {env}"
            + (
                f" (and unset {env} in your shell: .env wins only when it has one)"
                if _key_source(secrets, env) == "from your shell"
                else ""
            ),
        )
    if r.status_code == 404:
        return Check(
            cid,
            "Connections",
            title,
            "fail",
            f"{profile.provider} has no model {profile.model}: "
            f"{_provider_error(r, key)}",
            "Fix the model id in Settings → Keys & models → Models",
        )
    if r.is_success:
        return Check(
            cid,
            "Connections",
            title,
            "ok",
            f"key accepted, {profile.model} exists",
        )
    return Check(
        cid,
        "Connections",
        title,
        "warn",
        f"{profile.provider} answered {r.status_code}: {_provider_error(r, key)}",
    )


def _connect(
    home: Path,
    cfg: FathomConfig,
    secrets: Secrets,
    agent_models: dict[str, str],
    client: httpx.Client,
    hub_factory: Callable[[], contextlib.AbstractContextManager[Any]],
) -> list[Check]:
    from fathom.core.mcp_config import load_mcp_config
    from fathom.core.model_setup import never_chosen

    out: list[Check] = []
    names = list(_used_profiles(cfg, agent_models))
    emb = cfg.search.embedding_profile
    if emb and emb not in names:
        names.append(emb)
    for name in names:
        profile = cfg.models.get(name)
        if (
            profile is not None
            and profile.model.strip()  # none chosen yet: reported under Models
            and not never_chosen(name, profile, secrets)
        ):
            check = _probe_model(
                name, profile, secrets, client, _setup_command(cfg, name)
            )
            if name == emb and check.status == "fail":
                # search still works without it, by words only
                check.status = "warn"
                check.detail += "; until it answers, search matches words only"
            out.append(check)
    servers = sorted(load_mcp_config(home))
    if servers:
        with hub_factory() as hub:
            hub.start(servers)
            for server in servers:
                tools = hub.tools(server)
                if server in hub.errors:
                    out.append(
                        Check(
                            f"connect:mcp:{server}",
                            "Connections",
                            f"MCP server {server} starts",
                            "fail",
                            hub.errors[server],
                            f"fathom mcp-servers test {server} for the detail",
                        )
                    )
                else:
                    out.append(
                        Check(
                            f"connect:mcp:{server}",
                            "Connections",
                            f"MCP server {server} starts",
                            "ok",
                            f"{len(tools)} tools listed and recorded",
                        )
                    )
    return out


# -- entry point ------------------------------------------------------------------


def fathom_command() -> str:
    """How to type Fathom's command here: ``fathom`` when it is on the PATH,
    else ``uv run fathom`` (a clone run with uv, as on the owner's Mac)."""
    # Under `uv run` the project's .venv/bin is on the PATH only for this
    # process; the shell the owner types in may not have it.
    if os.environ.get("UV_RUN_RECURSION_DEPTH") or os.environ.get("UV"):
        return "uv run fathom"
    return "fathom" if shutil.which("fathom") else "uv run fathom"


_FATHOM_WORD = re.compile(r"(?<![\w/.-])fathom (?=[a-z]|--dummy )")


def _workflow_schedules(home: Path) -> list[Check]:
    """Workflows on a timer; no line when there are none."""
    from fathom.core.workflow_schedules import listing

    on = [s for s in listing(home) if s["enabled"]]
    if not on:
        return []
    bad = [f"{s['workflow']} ({s['problem']})" for s in on if s["problem"]]
    names = ", ".join(sorted({s["workflow"] for s in on}))
    return [
        Check(
            "workflow-schedules",
            "Running",
            "Workflows on a timer",
            "warn" if bad else "ok",
            f"can't run: {'; '.join(bad)}" if bad else f"{len(on)} on a timer ({names})",
            "Settings → Workflows" if bad else "",
        )
    ]


def _mail_capture(home: Path, cfg: FathomConfig) -> list[Check]:
    """Capture from email (F-037), when it is on: a source and safe senders."""
    from fathom.core import mail_capture as mc

    if not cfg.mail_capture.enabled:
        return []
    title = "Capture from email"
    try:
        spec = mc.source(home, cfg)
    except Exception as e:  # noqa: BLE001 - a broken plugin is reported elsewhere
        return [Check("mail-capture", "Running", title, "warn", str(e))]
    if spec is None:
        return [
            Check(
                "mail-capture",
                "Running",
                title,
                "warn",
                "on, but no mail source is set",
                "Settings → Integrations → Capture from email: pick an MCP server",
            )
        ]
    if not mc.senders(cfg) and spec["server"] != mc.DUMMY_SERVER:
        return [
            Check(
                "mail-capture",
                "Running",
                title,
                "warn",
                "on, but no safe senders: nothing is captured",
                "Add your own addresses under mail_capture.safe_senders",
            )
        ]
    label = mc.source_label(spec) or ""
    return [Check("mail-capture", "Running", title, "ok", f"reads {label}")]


def as_typed(text: str, command: str | None = None) -> str:
    """``text`` with each ``fathom <command>`` spelt as it is typed here."""
    command = command or fathom_command()
    if command == "fathom":
        return text
    return _FATHOM_WORD.sub(f"{command} ", text)


def run_checks(
    home: Path,
    *,
    connect: bool = False,
    client: httpx.Client | None = None,
    hub_factory: Callable[[], contextlib.AbstractContextManager[Any]] | None = None,
) -> list[Check]:
    """Every check, in the order to fix them. ``connect`` adds the checks that
    reach the model providers and MCP servers (no model turn, no tokens)."""
    home = Path(home)
    checks, cfg = _setup(home)
    if cfg is None:
        return _typed(checks)
    secrets = Secrets(home)
    try:
        agent_models, agent_errors = _agents(cfg, home)
    except Exception as exc:  # noqa: BLE001 - reported, never raised
        agent_models, agent_errors = {}, [str(exc)]
    checks.append(
        Check(
            "agents",
            "Setup",
            "Agents",
            "warn",
            "; ".join(agent_errors[:3]),
            "Fix the agent.yaml named (Settings → Agents)",
        )
        if agent_errors
        else Check("agents", "Setup", "Agents", "ok", "all load")
    )
    from fathom.core import dummy

    if dummy.enabled():
        checks.append(
            Check(
                "dummy",
                "Setup",
                "Dummy mode",
                "info",
                "on: no model is called, no MCP server is started, and models, keys and connections are not checked",
                "Run without --dummy (and without FATHOM_DUMMY) for a real run",
            )
        )
    for part in (
        lambda: [] if dummy.enabled() else _models(cfg, secrets, agent_models),
        lambda: _tools(home, cfg, secrets),
        lambda: _running(home, cfg),
    ):
        try:
            checks.extend(part())
        except Exception as exc:  # noqa: BLE001 - one broken part never hides the rest
            checks.append(
                Check(
                    "error",
                    "Setup",
                    "Doctor",
                    "fail",
                    f"a check stopped: {type(exc).__name__}: {exc}",
                )
            )
    if connect and not dummy.enabled():
        own = client is None
        client = client or httpx.Client(timeout=CONNECT_TIMEOUT_S)
        try:
            checks.extend(
                _connect(
                    home,
                    cfg,
                    secrets,
                    agent_models,
                    client,
                    hub_factory or (lambda: open_hub(home, cfg)),
                )
            )
            checks.extend(_monitoring_connects(cfg, secrets, client))
        finally:
            if own:
                client.close()
    return _typed(checks)


def _typed(checks: list[Check]) -> list[Check]:
    command = fathom_command()
    for c in checks:
        c.fix = as_typed(c.fix, command)
    return checks
