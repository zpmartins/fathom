"""Which values are secrets, and masking them, in one place.

Every surface that shows text the owner or a model may read (the web API,
the MCP server, approval prompts, the audit log, backups, notifications)
masks the same set: every ``.env`` value plus the values of the variables
the configuration names as secrets (model keys, notify and backup
credentials, systems' ``auth`` variables, and ``${NAME}`` references in
``mcp.json``), which may be set only in the process environment.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

MIN_LEN = 6  # shorter values are too common to mask

# An argument or header name whose value is shown as ``***`` in approval
# prompts and the audit log: a credential, whatever its value ("token",
# "x-api-key", "client_secret", "proxyAuthorization", "passwd", "Cookie",
# a bare "auth"). Names that merely contain "key" or "session" ("issue_key",
# "session_id") stay visible: the owner must see what they approve, and an
# edited approval sends back what the prompt showed.
SECRET_KEY = re.compile(
    r"(?i)(?:token|secret|passw|passphrase|api[_-]?key|access[_-]?key|"
    r"private[_-]?key|authorization|credential|cookie|bearer)"
    r"|(?:^|[^a-z0-9])auth(?:$|[^a-z0-9])"
)


def config_secret_names(cfg: Any, systems: dict[str, Any] | None = None) -> list[str]:
    """Env var names the configuration and ``systems`` hold secrets in."""
    from fathom.core.models import model_key_names

    names = set(model_key_names(cfg))
    notify = getattr(cfg, "notify", None)
    backup = getattr(cfg, "backup", None)
    tracing = getattr(cfg, "tracing", None)
    if tracing is not None and not tracing.model_fields_set:
        tracing = None  # monitoring never set up: no key to list or mask
    for n in (
        getattr(notify, "url_env", None),
        getattr(notify, "auth_env", None),
        getattr(backup, "auth_env", None),
        getattr(tracing, "api_key_env", None),
    ):
        if n:
            names.add(n)
    names.update(s.auth_env for s in (systems or {}).values() if s.auth_env)
    return sorted(names)


def secret_names(home: Path) -> set[str]:
    """Env var names whose values are secrets, read afresh from ``home``."""
    from fathom.core.config import load_config
    from fathom.core.mcp_config import load_mcp_config, referenced_secret_names
    from fathom.core.systems import load_systems
    from fathom.core.vault import Vault

    names: set[str] = set()
    # A broken config must not stop redaction: .env values are masked anyway.
    with contextlib.suppress(Exception):
        cfg = load_config(home)
        systems: dict[str, Any] = {}
        with contextlib.suppress(Exception):
            systems = load_systems(Vault(cfg.vault))[0]
        names.update(config_secret_names(cfg, systems))
    with contextlib.suppress(Exception):
        names.update(referenced_secret_names(load_mcp_config(home)))
    return names


def secret_values(home: Path) -> list[str]:
    """Every known secret value long enough to mask, longest first."""
    from fathom.core.secrets import Secrets

    return sorted(
        (
            v
            for v in Secrets(home).known_values(secret_names(home))
            if len(v) >= MIN_LEN
        ),
        key=len,
        reverse=True,
    )


def redactor_for(values: Iterable[str]) -> Callable[[Any], Any]:
    """A function that masks ``values`` (longest first) in a JSON-like value."""
    values = sorted((v for v in values if v), key=len, reverse=True)

    def walk(x: Any) -> Any:
        if isinstance(x, str):
            for v in values:
                x = x.replace(v, "***")
            return x
        if isinstance(x, dict):
            return {walk(k): walk(v) for k, v in x.items()}
        if isinstance(x, list | tuple):
            return [walk(v) for v in x]
        return x

    return walk if values else (lambda data: data)


def mask_cut_secrets(text: str, values: Iterable[str], min_len: int = MIN_LEN) -> str:
    """``text`` (a snippet cut from a longer text) with a secret cut at either
    end masked: the full-value redaction cannot see half a secret."""
    for v in values:
        for k in range(len(v) - 1, min_len - 1, -1):
            if text.endswith(v[:k]):
                text = text[:-k] + "***"
                break
        for k in range(len(v) - 1, min_len - 1, -1):
            if text.startswith(v[-k:]):
                text = "***" + text[k:]
                break
    return text


def mask_snippet(text: str, values: Iterable[str]) -> str:
    """``text`` (a search snippet: cut, with whitespace collapsed) with every
    secret masked: whole, with its whitespace collapsed (a multi-line key),
    or cut in half at either end."""
    values = list(values)
    collapsed = {" ".join(v.split()) for v in values if any(c.isspace() for c in v)}
    text = redactor_for([*values, *(c for c in collapsed if len(c) >= MIN_LEN)])(text)
    return mask_cut_secrets(text, [*values, *collapsed])
