"""``mcp.json`` loading, ``${NAME}`` secret expansion and secret redaction."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from fathom.core.config import ConfigError
from fathom.core.secrets import Secrets

_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
_REF_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_MIN_REDACT_LEN = 6


class McpServerCfg(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transport: Literal["stdio", "streamable_http", "sse"] = "stdio"
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    cwd: str | None = None
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    disabled: bool = False

    @model_validator(mode="before")
    @classmethod
    def _infer_transport(cls, data: Any) -> Any:
        if isinstance(data, dict) and "transport" not in data and data.get("url"):
            return {**data, "transport": "streamable_http"}
        return data

    @model_validator(mode="after")
    def _require_target(self) -> McpServerCfg:
        if self.transport == "stdio":
            if not self.command:
                raise ValueError("stdio server requires 'command'")
        elif not self.url:
            raise ValueError(f"{self.transport} server requires 'url'")
        return self


def _key_line(text: str, name: str) -> int | None:
    """1-based line of the ``"name":`` key at the top level of ``mcpServers``."""
    depth = 0
    in_str = False
    esc = False
    i = 0
    n = len(text)
    want = json.dumps(name)
    while i < n:
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            if depth == 2 and text.startswith(want, i):
                rest = text[i + len(want) :].lstrip()
                if rest.startswith(":"):
                    return text.count("\n", 0, i) + 1
            in_str = True
        elif c in "{[":
            depth += 1
        elif c in "}]":
            depth -= 1
        i += 1
    return None


def load_mcp_config(home: Path) -> dict[str, McpServerCfg]:
    """Parse ``home/mcp.json``; disabled servers are left out. A missing file is empty."""
    path = Path(home) / "mcp.json"
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(path, exc.lineno, f"invalid JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ConfigError(path, 1, "top level must be an object")
    servers = data.get("mcpServers", {})
    if not isinstance(servers, dict):
        raise ConfigError(
            path, _key_line(text, "mcpServers"), "mcpServers must be an object"
        )
    out: dict[str, McpServerCfg] = {}
    for name, raw in servers.items():
        line = _key_line(text, name)
        if not _NAME_RE.match(name):
            raise ConfigError(
                path, line, f"server name {name!r} must match ^[a-z][a-z0-9-]{{0,63}}$"
            )
        try:
            cfg = McpServerCfg.model_validate(raw)
        except ValidationError as exc:
            msgs = "; ".join(
                ".".join(str(p) for p in e["loc"]) + ": " + e["msg"]
                if e["loc"]
                else e["msg"]
                for e in exc.errors()
            )
            raise ConfigError(path, line, f"server '{name}': {msgs}") from exc
        if not cfg.disabled:
            out[name] = cfg
    return out


def _expand(value: str, secrets: Secrets) -> str:
    def sub(m: re.Match[str]) -> str:
        found = secrets.get(m.group(1))
        if found is None:
            raise KeyError(
                f"secret {m.group(1)} is not set (fathom secret set {m.group(1)})"
            )
        return found

    return _REF_RE.sub(sub, value)


def expand_secrets(cfg: McpServerCfg, secrets: Secrets) -> dict[str, Any]:
    """The connection details ``mcp_hub.connect`` takes, with ``${NAME}`` resolved.

    The result holds secret values: never log or print it.
    """
    if cfg.transport == "stdio":
        conn: dict[str, Any] = {
            "transport": "stdio",
            "command": cfg.command,
            "args": [_expand(a, secrets) for a in cfg.args],
        }
        if cfg.env:
            conn["env"] = {k: _expand(v, secrets) for k, v in cfg.env.items()}
        if cfg.cwd:
            conn["cwd"] = cfg.cwd
        return conn
    conn = {"transport": cfg.transport, "url": cfg.url}
    if cfg.headers:
        conn["headers"] = {k: _expand(v, secrets) for k, v in cfg.headers.items()}
    return conn


def referenced_secret_names(servers: dict[str, McpServerCfg]) -> set[str]:
    """Every ``${NAME}`` referenced in ``env``, ``args`` and ``headers`` of ``servers``."""
    names: set[str] = set()
    for cfg in servers.values():
        for v in [*cfg.args, *cfg.env.values(), *cfg.headers.values()]:
            names.update(_REF_RE.findall(v))
    return names


def redact_secrets(text: str, secrets: Secrets, names: Iterable[str] = ()) -> str:
    """Replace every known secret value of 6+ characters in ``text`` with ``***``.

    Known values are the ``.env`` values plus the values of ``names`` (which may
    come from the process environment).
    """
    values = [v for v in secrets.known_values(names) if len(v) >= _MIN_REDACT_LEN]
    for value in sorted(values, key=len, reverse=True):
        text = text.replace(value, "***")
    return text
