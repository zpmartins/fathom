"""Access tokens: one random token per Fathom home and use (the web UI's
``web_token``, MCP clients' ``mcp_token``), each kept 0600."""

from __future__ import annotations

import hmac
import os
import secrets
from pathlib import Path

TOKEN_FILE = "web_token"  # noqa: S105 (a file name, not a secret)
# for MCP clients over HTTP (/mcp); never the UI's
MCP_TOKEN_FILE = "mcp_token"  # noqa: S105 (a file name, not a secret)


def load_or_create_token(home: Path, name: str = TOKEN_FILE) -> str:
    """The token in ``<home>/<name>``; created (0600) on first use."""
    path = Path(home) / name
    if path.exists():
        token = path.read_text(encoding="utf-8").strip()
        if token:
            if path.stat().st_mode & 0o077:
                path.chmod(0o600)
            return token
    token = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token + "\n")
    path.chmod(0o600)
    return token


def token_matches(header: str | None, token: str) -> bool:
    """True when ``header`` is ``Bearer <token>`` (constant-time compare)."""
    if not header or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[len("Bearer ") :].encode(), token.encode())
