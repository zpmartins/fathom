"""The throw-away Fathom a live check runs in, and what a check may use."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from fathom.core.config import ModelProfile, load_config
from fathom.core.demo import seed_demo
from fathom.core.mcp_tools import set_permissions
from fathom.core.secrets import set_secret
from fathom.core.session import FathomSession
from fathom.core.vault import Vault

from . import services


class Failed(AssertionError):
    """The check did not pass; the message says what was seen."""


def check(ok: object, why: str) -> None:
    if not ok:
        raise Failed(why)


@dataclass
class Settings:
    """The one model (and search model) under test, with their keys."""

    chat: ModelProfile
    embedding: ModelProfile | None = None
    keys: dict[str, str] = field(default_factory=dict)


@dataclass
class World:
    home: Path
    vault: Vault
    log: Path
    notes: list[str] = field(default_factory=list)  # goes into the report

    def note(self, text: str) -> None:
        self.notes.append(text.strip())

    def session(self) -> FathomSession:
        return FathomSession(self.home)

    def write(self, rel: str, text: str) -> None:
        path = self.vault.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def demo(self) -> None:
        """Fill the empty home and vault with the demo's made-up company."""
        seed_demo(self.home, self.vault.root)

    def services(self, *names: str, only: str = "") -> None:
        """Connect the made-up mail and calendar servers."""
        script = str(Path(services.__file__))
        env = {"LIVE_LOG": str(self.log), "LIVE_ONLY": only}
        servers = {
            n: {"command": sys.executable, "args": [script, n], "env": env}
            for n in names
        }
        (self.home / "mcp.json").write_text(
            json.dumps({"mcpServers": servers}), encoding="utf-8"
        )
        for n in names:
            set_permissions(self.home, n, dict(services.TOOL_SETTINGS[n]), by="live")

    def calls(self) -> list[dict[str, Any]]:
        """Every call the mail and calendar servers got, in order."""
        if not self.log.exists():
            return []
        lines = self.log.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]

    def acted(self) -> list[str]:
        """The calls that were not reads: sending, forwarding, creating."""
        return [c["tool"] for c in self.calls() if c["tool"] not in services.READS]

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.vault.root), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout


def _config(vault: Path, settings: Settings, cap: float | None) -> dict[str, Any]:
    def dump(p: ModelProfile) -> dict[str, Any]:
        return p.model_dump(mode="json", exclude_none=True)

    data: dict[str, Any] = {
        "vault": str(vault),
        "models": {"main": dump(settings.chat)},
        "orchestrator": {"model": "main", "agents_dirs": ["agents"]},
        "search": {"embedding_profile": None},
    }
    if settings.embedding is not None:
        data["models"]["embedding"] = dump(settings.embedding)
        data["search"]["embedding_profile"] = "embedding"
    if cap is not None:
        data["budget"] = {"monthly_usd": cap}
    return data


@contextmanager
def world(settings: Settings, cap: float | None) -> Iterator[World]:
    """A new Fathom home and vault in a temporary folder, deleted afterwards.

    ``cap`` is what the run may still spend: as the home is new, its monthly
    budget is the budget of this check."""
    before = dict(os.environ)
    with tempfile.TemporaryDirectory(prefix="fathom-live-") as tmp:
        root = Path(tmp).resolve()
        home, vault = root / "home", root / "vault"
        home.mkdir(mode=0o700)
        config = yaml.safe_dump(_config(vault, settings, cap), sort_keys=False)
        (home / "config.yaml").write_text(config, encoding="utf-8")
        for name, value in settings.keys.items():
            set_secret(home, name, value)
        try:
            os.environ["FATHOM_HOME"] = str(home)
            os.environ.pop("FATHOM_VAULT", None)  # would open the owner's vault
            check(load_config(home).vault == vault, "the test home has the wrong vault")
            yield World(home, Vault(vault), root / "calls.jsonl")
        finally:
            os.environ.clear()
            os.environ.update(before)
