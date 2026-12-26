"""Corporate system pages (``wiki/systems/<name>.md``) and their checks.

A page holds the system's URL, how to explore it and the limits the owner set.
It never holds a secret: ``auth`` is only ``env:<NAME>``, the name of a secret
in ``.env``.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote, urljoin, urlsplit

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    ValidationError,
    field_validator,
    model_validator,
)

from fathom.core.mcp_config import redact_secrets
from fathom.core.secrets import Secrets
from fathom.core.text import split_page
from fathom.core.vault import Vault

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
AUTH_RE = re.compile(r"^env:[A-Z][A-Z0-9_]*$")
ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
# Pasted keys that also match ENV_NAME_RE: AWS access key ids, and long
# all-caps tokens with digits and no underscore.
_AWS_KEY_ID_RE = re.compile(
    r"^(?:A3T[A-Z0-9]|AKIA|ASIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA|ABIA|ACCA)[A-Z0-9]{16}$"
)


def looks_like_key(value: str) -> bool:
    """Whether an all-caps ``value`` looks like a pasted key, not a name."""
    if _AWS_KEY_ID_RE.fullmatch(value):
        return True
    return len(value) >= 20 and "_" not in value and any(c.isdigit() for c in value)


AUTH_ERROR = "auth must be env:NAME; never put a secret in a page"
_MIN_LEAK_LEN = 6


class SystemSpec(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(pattern=NAME_RE.pattern)
    title: str = ""
    kind: Literal["api", "web", "mcp"]
    base_url: HttpUrl
    auth: str | None = None
    auth_header: str = "Authorization"
    auth_scheme: str = "Bearer"
    hosts: list[str] = Field(default_factory=list)
    paths: list[str] = Field(default_factory=list)
    methods: list[str] = Field(default_factory=lambda: ["GET"])
    safe_actions: list[str] = Field(default_factory=list)
    max_requests: int = 20
    max_pages: int = 10
    explore_mode: Literal["step", "read-only", "free"] = "read-only"
    over_limit: Literal["ask", "deny"] = "ask"
    mcp_server: str | None = None

    @field_validator("auth")
    @classmethod
    def _auth_is_env_ref(cls, v: str | None) -> str | None:
        if v is not None and not AUTH_RE.fullmatch(v):
            raise ValueError(AUTH_ERROR)
        return v

    @field_validator("paths")
    @classmethod
    def _paths_signed(cls, v: list[str]) -> list[str]:
        for item in v:
            if not isinstance(item, str) or item[:1] not in ("+", "-"):
                raise ValueError("paths items must start with + or -")
        return v

    @model_validator(mode="after")
    def _finish(self) -> SystemSpec:
        if not self.title:
            self.title = self.name
        if not self.hosts and self.base_url.host:
            self.hosts = [self.base_url.host]
        self.methods = [m.upper() for m in self.methods]
        if self.kind == "mcp" and not self.mcp_server:
            raise ValueError("mcp_server is required when kind is mcp")
        return self

    @property
    def auth_env(self) -> str | None:
        """The ``.env`` name ``auth`` refers to."""
        return self.auth.removeprefix("env:") if self.auth else None


def systems_dir(vault: Vault) -> Path:
    return vault.root / "wiki" / "systems"


def _messages(exc: ValidationError) -> str:
    """Error text without the offending input values (they may be secrets)."""
    parts = []
    for e in exc.errors():
        msg = e["msg"].removeprefix("Value error, ")
        loc = ".".join(str(p) for p in e["loc"])
        parts.append(f"{loc}: {msg}" if loc and loc not in msg else msg)
    return "; ".join(parts)


def _parse(path: Path) -> SystemSpec:
    fm, _ = split_page(path.read_text(encoding="utf-8", errors="replace"))
    if not fm:
        raise ValueError("missing frontmatter")
    if fm.get("name", path.stem) != path.stem:
        raise ValueError(f"name must match the file name '{path.stem}'")
    data = {k: v for k, v in fm.items() if k != "name"}
    try:
        return SystemSpec.model_validate({**data, "name": path.stem})
    except ValidationError as e:
        raise ValueError(_messages(e)) from None


def load_systems(
    vault: Vault,
) -> tuple[dict[str, SystemSpec], list[tuple[Path, str]]]:
    """Valid systems by name, and ``(page, message)`` for each invalid page."""
    found: dict[str, SystemSpec] = {}
    errors: list[tuple[Path, str]] = []
    folder = systems_dir(vault)
    if not folder.is_dir():
        return found, errors
    for page in sorted(folder.glob("*.md")):
        try:
            found[page.stem] = _parse(page)
        except (ValueError, OSError) as e:
            errors.append((page, str(e)))
    return found, errors


def leaked_secret_names(
    text: str, secrets: Secrets, names: Iterable[str] = ()
) -> list[str]:
    """Names of the known secrets whose value (6+ characters) is in ``text``:
    every ``.env`` entry plus ``names`` resolved from ``.env`` or the process
    environment. Only names are returned, never values."""
    known = dict(secrets.env_items())
    for name in names:
        if name not in known and (value := secrets.get(name)):
            known[name] = value
    return sorted(
        var
        for var, value in known.items()
        if len(value) >= _MIN_LEAK_LEN and value in text
    )


def secret_names(vault: Vault, extra: Iterable[str] = ()) -> list[str]:
    """The secret names to scan for: every valid system page's ``auth`` name
    plus ``extra`` (the model key names), so secrets that live only in the
    environment (the Docker case) are found too."""
    systems, _ = load_systems(vault)
    names = {s.auth_env for s in systems.values() if s.auth_env}
    return sorted(names | set(extra))


def system_check(
    vault: Vault,
    name: str,
    secrets: Secrets | None,
    extra_names: Iterable[str] = (),
) -> list[str]:
    """Problems with a system page: schema errors, a secret value written in
    the page (reported by variable name, never by value) and a missing auth
    secret. Empty when the page is fine. The leak scan covers ``.env``, every
    system's auth variable and ``extra_names`` (the model keys), from ``.env``
    or the environment."""
    page = systems_dir(vault) / f"{name}.md"
    if not NAME_RE.fullmatch(name) or not page.is_file():
        return [f"no system page wiki/systems/{name}.md"]
    problems: list[str] = []
    spec: SystemSpec | None = None
    try:
        spec = _parse(page)
    except (ValueError, OSError) as e:
        problems.append(str(e))
    if secrets is not None:
        text = page.read_text(encoding="utf-8", errors="replace")
        names = secret_names(vault, extra_names)
        if spec is not None and spec.auth_env:
            names.append(spec.auth_env)
        for var in leaked_secret_names(text, secrets, names):
            problems.append(
                f"the page contains the value of {var}; remove it and "
                f"reference it as auth: env:{var}"
            )
        if spec is not None and spec.auth_env and not secrets.is_set(spec.auth_env):
            problems.append(
                f"auth secret {spec.auth_env} is not set "
                f"(fathom secret set {spec.auth_env})"
            )
    return problems


def describe_systems(
    systems: dict[str, SystemSpec],
    errors: list[tuple[Path, str]],
    secrets: Secrets | None,
) -> str:
    """One line per system for agents; names only, never secret values."""
    lines = []
    for s in systems.values():
        auth = ""
        if s.auth_env:
            ok = secrets is not None and secrets.is_set(s.auth_env)
            auth = f", auth {s.auth_env} ({'set' if ok else 'not set'})"
        lines.append(
            f"- {s.name}: {s.kind}, {s.base_url}{auth}, {s.explore_mode}, "
            f"max_requests {s.max_requests}, max_pages {s.max_pages} "
            f"([[{s.name}]])"
        )
    lines.extend(f"- invalid page {p.name}: {msg}" for p, msg in errors)
    return "\n".join(lines) if lines else "No systems registered."


def redact_for_systems(
    text: str, secrets: Secrets | None, systems: dict[str, SystemSpec]
) -> str:
    """``text`` with every ``.env`` value and every system auth value masked."""
    if secrets is None:
        return text
    names = [s.auth_env for s in systems.values() if s.auth_env]
    return redact_secrets(text, secrets, names)


def render_page(spec: SystemSpec, description: str) -> str:
    """The page text for ``spec``; ``auth`` is always ``env:NAME``."""
    fm: dict[str, object] = {
        "type": "system",
        "title": spec.title,
        "kind": spec.kind,
        "base_url": str(spec.base_url),
    }
    if spec.auth:
        fm["auth"] = spec.auth
    fm.update(
        hosts=spec.hosts,
        paths=spec.paths,
        methods=spec.methods,
        safe_actions=spec.safe_actions,
        max_requests=spec.max_requests,
        max_pages=spec.max_pages,
        explore_mode=spec.explore_mode,
        over_limit=spec.over_limit,
    )
    if spec.mcp_server:
        fm["mcp_server"] = spec.mcp_server
    head = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True).rstrip()
    return f"---\n{head}\n---\n# {spec.title}\n\n{description.strip()}\n"


def proposed_rules(spec: SystemSpec) -> list[dict[str, str]]:
    """Approval rules suggested when registering ``spec``."""
    src = f"system:{spec.name}"
    if spec.kind == "api":
        return [
            {
                "source": src,
                "tool": "http_request",
                "when": "method == 'GET'",
                "decision": "allow",
            },
            {"source": src, "tool": "http_request", "decision": "ask"},
        ]
    if spec.kind == "web":
        from fathom.core.web_tools import (  # web_tools imports this module
            WEB_ACTION_TOOLS,
            WEB_NAV_TOOLS,
            WEB_READ_TOOLS,
        )

        reads = "|".join([*sorted(WEB_NAV_TOOLS), *sorted(WEB_READ_TOOLS)])
        actions = "|".join(sorted(WEB_ACTION_TOOLS))
        return [
            {"source": src, "tool": reads, "decision": "allow"},
            {
                "source": src,
                "tool": "click",
                "when": "target in system.safe_actions",
                "decision": "allow",
            },
            {"source": src, "tool": actions, "decision": "ask"},
        ]
    return []


# -- request URLs and the limit gate ------------------------------------------

_DEFAULT_PORTS = {"http": 80, "https": 443}
_UNSAFE_CHARS = re.compile(r"[\x00-\x1f\x7f\\]")


def _decoded(text: str) -> str:
    """``text`` percent-decoded until it no longer changes (double encoding)."""
    for _ in range(5):
        nxt = unquote(text)
        if nxt == text:
            break
        text = nxt
    return text


def _port(parts: Any) -> int | None:
    try:
        return parts.port or _DEFAULT_PORTS.get(parts.scheme)
    except ValueError:
        return None


def resolve_system_url(spec: SystemSpec, path: Any) -> tuple[str | None, str]:
    """The URL ``path`` resolves to under ``spec.base_url`` and its decoded path,
    or ``(None, reason)`` when the request would leave the system.

    ``path`` must be relative to ``base_url`` (or an absolute path on its host):
    absolute and scheme-relative URLs, dot segments (``..`` and ``.``, also
    percent-encoded), empty segments (``//``), an encoded ``/``, backslashes
    and control characters are refused, so the path the gate checks is the
    path the server sees. The resolved URL (percent-decoded) must keep the
    base URL's scheme, host and port with the host in ``hosts``.
    """
    if not isinstance(path, str):
        return None, "path must be a string"
    decoded = _decoded(path)
    if _UNSAFE_CHARS.search(decoded):
        return None, "path contains a backslash or a control character"
    split = urlsplit(path)
    if split.scheme or split.netloc or decoded.lstrip().startswith("//"):
        return None, "path must be relative to the system's base_url, not a URL"
    if ":" in decoded.split("/", 1)[0].split("?", 1)[0]:
        return None, "path must be relative to the system's base_url, not a URL"
    raw_path = urlsplit(path).path
    if _decoded(raw_path).count("/") != raw_path.count("/"):
        return None, "path must not contain an encoded '/'"
    segments = urlsplit(decoded).path.split("/")
    if any(seg in (".", "..") for seg in segments):
        return None, "path must not contain '.' or '..' segments"
    if "" in segments[1:-1]:
        return None, "path must not contain empty segments ('//')"
    base = str(spec.base_url)
    url = urljoin(base, path)
    want, got = urlsplit(base), urlsplit(_decoded(url))
    if (
        got.scheme != want.scheme
        or (got.hostname or "") != (want.hostname or "")
        or _port(got) != _port(want)
        or got.username is not None
        or got.password is not None
    ):
        return None, "the URL leaves the system's scheme, host or port"
    hosts = {h.lower() for h in spec.hosts}
    if (got.hostname or "").lower() not in hosts:
        return None, f"host {got.hostname} is not in the system's hosts"
    if "//" in (got.path or "/"):
        return None, "path must not contain empty segments ('//')"
    return url, got.path or "/"


def _holds(prefix: str, path: str) -> bool:
    """Whether the ``+`` prefix holds ``path`` on a segment boundary."""
    p = prefix.rstrip("/")
    return path == p or path.startswith(p + "/")


def path_outside(system: SystemSpec, path: str) -> str | None:
    """Why the decoded ``path`` is outside the system's ``paths`` (a ``-``
    prefix blocks it, or ``+`` prefixes exist and none holds it), else None.

    A ``+`` prefix holds a path on a segment boundary only (``+/a/b`` holds
    ``/a/b`` and ``/a/b/c``, not ``/a/bc``); a ``-`` prefix is a raw,
    case-folded string prefix, which blocks more."""
    blocked = [p[1:] for p in system.paths if p.startswith("-")]
    allowed_paths = [p[1:] for p in system.paths if p.startswith("+")]
    folded = path.casefold()
    for prefix in blocked:  # case-folded: a blocked prefix blocks more
        if folded.startswith(prefix.casefold()):
            return f"path {path} is blocked ({prefix})"
    if allowed_paths and not any(_holds(p, path) for p in allowed_paths):
        return f"path {path} is outside the allowed paths"
    return None


def url_in_system(spec: SystemSpec, url: Any) -> bool:
    """Whether the full ``url`` is inside ``spec``: the base URL's scheme and
    port, a host in ``hosts``, no user info, and a path that
    ``resolve_system_url`` accepts and ``paths`` allows."""
    if not isinstance(url, str) or _UNSAFE_CHARS.search(_decoded(url)):
        return False
    try:
        got = urlsplit(url)
    except ValueError:
        return False
    want = urlsplit(str(spec.base_url))
    if (
        got.scheme != want.scheme
        or not got.hostname
        or got.hostname.lower() not in {h.lower() for h in spec.hosts}
        or _port(got) != _port(want)
        or got.username is not None
        or got.password is not None
    ):
        return False
    # The same path rules as http_request, against this URL's own origin.
    origin = spec.model_copy(update={"base_url": f"{got.scheme}://{got.netloc}/"})
    path = got.path or "/"
    resolved, decoded = resolve_system_url(
        origin, f"{path}?{got.query}" if got.query else path
    )
    return resolved is not None and path_outside(spec, decoded) is None


def _calls_before(messages: tuple, call_id: str, tool: str, system: str) -> int:
    """How many ``tool`` calls to ``system`` the agent's messages hold up to and
    including ``call_id`` (0 when the call is not found)."""
    n = 0
    for msg in messages:
        for tc in getattr(msg, "tool_calls", None) or []:
            args = tc.get("args") if isinstance(tc, dict) else None
            if (
                tc.get("name") == tool
                and isinstance(args, dict)
                and args.get("system") == system
            ):
                n += 1
            if tc.get("id") == call_id:
                return n
    return 0


class SystemGate:
    """Per-turn limits for system tools. ``check`` returns a floor (``ask`` or
    ``deny``, the system's ``over_limit``) and its reason when a call leaves the
    system's methods or paths or exceeds its request budget; the approval
    middleware applies a floor only when it is stricter than the policy.

    The budget is taken when a call is decided, not when it runs, so parallel
    calls in one model step cannot all slip under ``max_requests``. Each call
    (by tool-call id) reserves one slot the first time it is checked; checking
    it again (audit, resume) gives the same slot. A call's number is the larger
    of its slot this turn and its position among the agent's calls to the
    system, so a resume in a new process (empty counters) keeps its floor.
    """

    def __init__(self, systems: dict[str, SystemSpec]) -> None:
        self.systems = systems
        self._counts: dict[tuple[str, str], int] = {}
        self._slots: dict[tuple[str, str, str], int] = {}
        self._lock = threading.Lock()

    def reset(self) -> None:
        """Forget this turn's counts (called at the start of every turn)."""
        with self._lock:
            self._counts.clear()
            self._slots.clear()

    def count(self, system_name: str, kind: str) -> int:
        """Add one ``kind`` (``requests``, ``pages``) for ``system_name``."""
        with self._lock:
            return self._count(system_name, kind)

    def _count(self, system_name: str, kind: str) -> int:
        key = (system_name, kind)
        self._counts[key] = self._counts.get(key, 0) + 1
        return self._counts[key]

    def used(self, system_name: str, kind: str) -> int:
        with self._lock:
            return self._counts.get((system_name, kind), 0)

    def reserve(self, system_name: str, kind: str, call_id: str) -> int:
        """The slot of ``call_id`` (1-based), taking a new one on first sight."""
        with self._lock:
            key = (system_name, kind, call_id)
            if key not in self._slots:
                self._slots[key] = self._count(system_name, kind)
            return self._slots[key]

    def check_pages(
        self, system: SystemSpec, *, call_id: str | None = None, before: int = 0
    ) -> tuple[Literal["ask", "deny"], str] | None:
        """The floor for a navigation to ``system`` past its ``max_pages`` this
        turn. Like the request budget, a call (by id) takes its slot when it is
        decided; ``before`` is its position among the agent's navigations to
        the system (from the messages), so a resume keeps its floor."""
        if call_id:
            number = max(self.reserve(system.name, "pages", call_id), before)
        else:
            number = self.used(system.name, "pages") + 1
        if number > system.max_pages:
            return system.over_limit, f"over max_pages ({system.max_pages})"
        return None

    def check(
        self,
        tool_name: str,
        args: dict,
        system: SystemSpec,
        *,
        call_id: str | None = None,
        messages: tuple = (),
    ) -> tuple[Literal["ask", "deny"], str] | None:
        if tool_name != "http_request":
            return None
        if call_id:
            number = max(
                self.reserve(system.name, "requests", call_id),
                _calls_before(messages, call_id, tool_name, system.name),
            )
        else:
            number = self.used(system.name, "requests") + 1
        floor = system.over_limit
        method = args.get("method")
        method = method.upper() if isinstance(method, str) else ""
        if method not in system.methods:
            allowed = ", ".join(system.methods) or "none"
            return floor, f"method {method or '?'} not in methods ({allowed})"
        url, path = resolve_system_url(system, args.get("path"))
        if url is None:
            return floor, f"outside the system: {path}"
        outside = path_outside(system, path)
        if outside is not None:
            return floor, outside
        if number > system.max_requests:
            return floor, f"over max_requests ({system.max_requests})"
        return None


# -- registering a system (fathom systems add, Settings → Systems) -------------


class SystemInputError(ValueError):
    """Input that cannot be registered; the message never holds the inputs."""


def check_auth_name(var: str, secrets: Secrets, names: Iterable[str]) -> str:
    """``var`` as a secret's *name*; refuses anything that looks like a key."""
    var = var.strip().removeprefix("env:")
    if (
        not ENV_NAME_RE.fullmatch(var)
        or looks_like_key(var)
        or var in secrets.known_values(names)
    ):
        raise SystemInputError(
            "that looks like a secret, not a variable name; store the key with "
            "'fathom secret set NAME' (or Settings → Keys) and give NAME here"
        )
    return var


def register_system(
    vault: Vault,
    secrets: Secrets,
    model_keys: Iterable[str],
    *,
    name: str,
    url: str,
    kind: str,
    description: str,
    auth_env: str | None = None,
    mcp_server: str | None = None,
) -> SystemSpec:
    """Write ``wiki/systems/<name>.md`` and commit it. ``auth_env`` must have
    passed :func:`check_auth_name`. Raises SystemInputError (never echoing
    the inputs, which may hold a pasted key)."""
    if not NAME_RE.fullmatch(name):
        raise SystemInputError("name must match ^[a-z][a-z0-9-]{0,63}$")
    page = systems_dir(vault) / f"{name}.md"
    if page.exists():
        raise SystemInputError(f"system '{name}' already exists")
    names = secret_names(vault, model_keys)
    if auth_env:
        names.append(auth_env)
    try:
        spec = SystemSpec.model_validate(
            {
                "name": name,
                "title": name,
                "kind": kind,
                "base_url": url,
                "auth": f"env:{auth_env}" if auth_env else None,
                "mcp_server": mcp_server or None,
            }
        )
    except ValidationError as e:
        raise SystemInputError(_messages(e)) from None
    text = render_page(spec, description)
    # Raw inputs too: YAML may fold a long value across lines.
    leaked = leaked_secret_names(f"{text}\n{url}\n{description}", secrets, names)
    if leaked:
        raise SystemInputError(
            f"the page would contain the value of {', '.join(leaked)}; remove it "
            "(not registered)"
        )
    with vault.lock():
        vault.commit_owner_edits()
        if page.exists():  # made while waiting for the lock
            raise SystemInputError(f"system '{name}' already exists")
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(text, encoding="utf-8")
        vault.commit(f"fathom: register system {name}")
    return spec
