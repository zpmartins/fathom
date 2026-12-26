"""Agents never change Fathom's settings: only the owner does.

Settings are the files in the Fathom home (``config.yaml``,
``approvals.yaml``, ``mcp.json``, ``mcp_tools.json``, ``.env``, the agents
and routines folders, the tokens) and the system pages in
``wiki/systems/`` (they decide where secrets are sent). The owner changes
them in Settings, with the ``fathom`` CLI or in an editor; an agent cannot,
whatever ``approvals.yaml`` says and whatever the owner answers to a prompt.

:class:`SettingsGuard` is a locked **deny** floor the approval middleware
puts on every tool call, from any source (built-in, custom, MCP server,
corporate system):

- a call whose arguments name a path inside the Fathom home or an agents
  folder (an absolute path, ``~/...``, or a ``/vault/...`` path that resolves
  there, symlinks followed); prose arguments (``content``, ``body``,
  ``message``, ``query``...) are not read, and for Fathom's own tools only
  the arguments that name a place (``file_path``, ``path``, ``url``...);
- a call whose arguments, or the corporate system it goes to, name Fathom's
  own web server (its API changes settings), on its host or any loopback
  address and its port.

Writes under ``/vault/wiki/systems/`` are refused by
``policy.locked_floor``. The Fathom MCP server exposes no settings tool, and
the token MCP clients get is refused by the web UI's API.
"""

from __future__ import annotations

import functools
import os
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SETTINGS_REASON = (
    "locked: agents cannot read or change Fathom's settings (the Fathom home, "
    "agent folders); only the owner changes them, in Settings or with the fathom CLI"
)
WEB_REASON = (
    "locked: agents cannot use Fathom's own web server or its API; "
    "only the owner changes settings"
)

# A path-looking token: an absolute path, ~ or ~/..., or a file: URL.
_PATH_TOKEN = re.compile(r"(?:file://)?(?:~(?=/|$|[\s\"'])|/)[^\s\"'<>|;,()]*")
# A URL with a scheme, or a bare ``host:port`` address (``localhost:8765/api``).
_URL = re.compile(
    r"[a-z][a-z0-9+.-]*://[^\s\"'<>]+|(?<![\w./@-])[\w.\[\]:-]+:\d{1,5}(?:/[^\s\"'<>]*)?",
    re.IGNORECASE,
)
# A relative path: no spaces or URL scheme, and a dot-folder or a slash.
_RELATIVE = re.compile(r"(?:\.\.?/)*\.?[\w.-]+(?:/[\w.-]+)*/?")
_RUNNING_WEB: set[tuple[str, int]] = set()


def note_web_server(host: str, port: int) -> None:
    """Record the address ``fathom serve`` bound the web server to (it can
    differ from ``web:`` in config.yaml, with ``--host`` and ``--port``)."""
    _RUNNING_WEB.add((host, port))


def running_web() -> set[tuple[str, int]]:
    return set(_RUNNING_WEB)


def _is_local(host: str) -> bool:
    """A name or address for this machine: loopback in any spelling
    (``127.0.0.2``, ``2130706433``, ``0x7f000001``, ``localhost.``), the
    unspecified address, or this machine's own names and addresses."""
    import ipaddress
    import socket

    host = host.strip("[]").rstrip(".")
    if host in ("localhost", "") or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is None and re.fullmatch(r"[0-9a-fx.]+", host):
        # The short and numeric IPv4 forms the C resolver accepts:
        # 127.1, 2130706433, 0x7f000001, 0177.0.0.1.
        try:
            ip = ipaddress.IPv4Address(socket.inet_aton(host))
        except OSError:
            ip = None
    if ip is not None:
        if ip.is_loopback or ip.is_unspecified:
            return True
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is not None and (mapped.is_loopback or mapped.is_unspecified):
            return True
    names, addresses = _own_names()
    return host in names or (ip is not None and str(ip) in addresses)


@functools.cache
def _own_names() -> tuple[frozenset[str], frozenset[str]]:
    """This machine's names and addresses (looked up once)."""
    import socket

    try:
        name = socket.gethostname().lower()
        names = {name, socket.getfqdn().lower()}
        addresses = {str(a[4][0]) for a in socket.getaddrinfo(name, None)}
    except OSError:
        return frozenset(), frozenset()
    return frozenset(names), frozenset(addresses)


_MAX_STRINGS = 2_000


# Arguments that hold prose (a page's text, a message, a search) rather than
# a place to act on: a page about Fathom may well mention ~/.fathom/config.yaml.
_PROSE_KEYS = frozenset(
    {
        "content",
        "old_string",
        "new_string",
        "body",
        "text",
        "message",
        "comment",
        "description",
        "summary",
        "subject",
        "note",
        "notes",
        "title",
        "query",
        "question",
        "answer",
        "reason",
    }
)
# For Fathom's own tools only these name a place: they reach /vault/ and the
# read-only /fathom/ only, and their other arguments are text.
_BUILTIN_PLACE_KEYS = frozenset({"file_path", "path", "url", "target"})


def _strings(
    value: Any, depth: int = 0, only: frozenset[str] | None = None
) -> Iterator[str]:
    """Every string in ``value`` that names a place, depth-limited: dict keys
    and values, except values under prose keys (``_PROSE_KEYS``). With
    ``only``, just the values under those top-level keys."""
    if depth > 12:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            key = k if isinstance(k, str) else ""
            if only is not None and depth == 0 and key not in only:
                continue
            if key.lower() in _PROSE_KEYS:
                continue
            if key and only is None:
                yield key
            yield from _strings(v, depth + 1)
    elif isinstance(value, (list, tuple, set)):
        for v in value:
            yield from _strings(v, depth + 1)


def _real(path: Path) -> Path:
    try:
        return Path(os.path.realpath(path))
    except (OSError, ValueError):
        return path


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.relative_to(folder)
    except ValueError:
        return False
    return True


@dataclass(frozen=True)
class SettingsGuard:
    """The locked deny floor for settings. ``protected``: the Fathom home
    and the agents folders; ``vault``: the vault root (``/vault/...`` paths
    resolve there); ``web``: Fathom's own web server as ``(host, port)``."""

    protected: tuple[Path, ...]
    vault: Path | None = None
    web: tuple[str, int] | None = None
    _folded: bool = field(default=False, compare=False)

    @classmethod
    def for_home(
        cls,
        home: Path,
        vault: Path | None = None,
        agents_dirs: Iterable[Path] = (),
        web: tuple[str, int] | None = None,
    ) -> SettingsGuard:
        home = Path(home).expanduser()
        dirs = [home, *(Path(d).expanduser() for d in agents_dirs)]
        dirs = [d if d.is_absolute() else home / d for d in dirs]
        protected = tuple(dict.fromkeys(_real(d) for d in dirs))
        folded = sys_case_insensitive(home)
        return cls(
            protected=protected,
            vault=_real(Path(vault).expanduser()) if vault is not None else None,
            web=web,
            _folded=folded,
        )

    # -- paths ---------------------------------------------------------------

    def _norm(self, p: Path) -> Path:
        return Path(str(p).casefold()) if self._folded else p

    def is_protected(self, path: Path) -> bool:
        """True when ``path`` (resolved) is inside the home or an agents
        folder, and not inside a vault that itself lives in that folder."""
        real = self._norm(_real(path))
        hits = [f for f in map(self._norm, self.protected) if _inside(real, f)]
        if not hits:
            return False
        if self.vault is not None and _inside(real, self._norm(self.vault)):
            # A vault inside the home: its own files are not settings, unless
            # the protected folder (an agents folder) is itself in the vault.
            vault = self._norm(self.vault)
            return any(_inside(f, vault) for f in hits)
        return True

    def _candidates(self, text: str, relative: bool = False) -> Iterator[Path]:
        if "$" in text:
            text = os.path.expandvars(text)  # $HOME/.fathom, ${HOME}/.fathom
        if relative:
            # A whole argument that is a relative path, for a tool that runs
            # elsewhere (an MCP server, a custom tool): it may be resolved
            # against the user's home or Fathom's working folder.
            token = text.strip().removeprefix("./")
            if (
                token
                and not token.startswith(("/", "~"))
                and _RELATIVE.fullmatch(token)
            ):
                for base in (Path.home(), Path.cwd()):
                    # A base inside the Fathom home would block every path.
                    if not self.is_protected(base):
                        yield base / token
        for m in _PATH_TOKEN.finditer(text):
            token = m.group(0)
            token = token.removeprefix("file://")
            if token.startswith("~"):
                yield Path(os.path.expanduser(token))
                continue
            if token in ("/", ""):
                continue
            if token == "/vault" or token.startswith("/vault/"):  # noqa: S105 (a file name / path word, not a secret)
                if self.vault is not None:
                    rel = token[len("/vault") :].lstrip("/")
                    yield self.vault / rel
                continue
            yield Path(token)

    def names_settings(self, args: Any, only: frozenset[str] | None = None) -> bool:
        for i, text in enumerate(_strings(args, only=only)):
            if i > _MAX_STRINGS:
                return True  # fail closed on an absurd argument tree
            for path in self._candidates(text, relative=only is None):
                if self.is_protected(path):
                    return True
        return False

    # -- the web server ----------------------------------------------------------

    def _is_web(self, url: str) -> bool:
        if self.web is None:
            return False
        from urllib.parse import urlsplit

        if "://" not in url[:12]:
            url = f"http://{url}"
        try:
            parts = urlsplit(url)
            host = (parts.hostname or "").lower()
            port = parts.port
        except ValueError:
            return False  # no valid port: it cannot reach the server
        if port is None:
            port = {"http": 80, "https": 443, "ws": 80, "wss": 443}.get(
                parts.scheme.lower()
            )
        web_host, web_port = self.web
        ports = {web_port, *(p for _, p in running_web())}
        if port not in ports:
            return False
        hosts = {web_host.lower(), *(h.lower() for h, _ in running_web())}
        return host.strip("[]") in {h.strip("[]") for h in hosts} or _is_local(host)

    def names_web(
        self,
        args: Any,
        system: dict | None = None,
        only: frozenset[str] | None = None,
    ) -> bool:
        texts = list(_strings(args, only=only))
        if isinstance(system, dict) and isinstance(system.get("base_url"), str):
            texts.append(system["base_url"])
        return any(self._is_web(m.group(0)) for t in texts for m in _URL.finditer(t))

    # -- the floor -----------------------------------------------------------------

    def floor(
        self,
        name: str,
        args: Any,
        system: dict | None = None,
        source: str = "builtin",
    ) -> tuple[str, str] | None:
        """``("deny", reason)`` when the call touches settings, else None.

        Prose arguments (a page's content, a message, a query) are not read:
        text may mention a path without acting on it. For Fathom's own tools
        (``builtin``) only the arguments that name a place are read. Any error
        fails closed (deny)."""
        only = _BUILTIN_PLACE_KEYS if source == "builtin" else None
        try:
            if self.names_settings(args, only):
                return "deny", SETTINGS_REASON
            if self.names_web(args, system, only):
                return "deny", WEB_REASON
        except Exception:  # noqa: BLE001 - fail closed
            return "deny", SETTINGS_REASON
        return None


def sys_case_insensitive(folder: Path) -> bool:
    """True on a case-insensitive filesystem (macOS by default)."""
    folder = Path(folder)
    probe = folder if folder.exists() else folder.parent
    try:
        upper = Path(str(probe).upper())
        lower = Path(str(probe).lower())
        if upper == lower:
            return False
        return upper.exists() and lower.exists() and os.path.samefile(upper, lower)
    except OSError:
        return False
