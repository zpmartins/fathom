"""``fathom first-run``: the owner's live checks, one step at a time.

Fathom's tests run offline against a scripted model. The checks that need a
real model, real keys and real accounts (the roadmap's "Owner live checks")
are the owner's to run. This module holds those steps in order, what each one
proves, the command it runs and what it may cost, and keeps a record of each
answer in ``<home>/first-run.json`` so a run can stop and pick up later, and
so the results can be pasted back (``fathom first-run --list``).

Nothing here starts a model by itself: the CLI asks before every step, and the
steps run as ordinary ``fathom`` commands in a child process.
"""

from __future__ import annotations

import contextlib
import json
import os
import shlex
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fathom.core.config import FathomConfig

STATE_FILE = "first-run.json"
Outcome = Literal["passed", "failed", "skipped", "looked-wrong"]
OUTCOMES: tuple[Outcome, ...] = ("passed", "failed", "skipped", "looked-wrong")


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    why: str  # what a pass proves
    command: tuple[str, ...]  # a fathom command (or, with shell, any program)
    cost: str  # what running it may cost or touch
    look_for: str  # what the owner checks in the output
    model: bool = False  # runs a model turn
    program: str = "fathom"  # "fathom", or another program on the PATH
    env: tuple[tuple[str, str], ...] = ()
    # why the step cannot run here (cfg, home, cwd), or None
    needs: Callable[[FathomConfig, Path, Path], str | None] | None = None

    def shown(self) -> str:
        env = " ".join(f"{k}={v}" for k, v in self.env)
        if self.program == "fathom":
            from fathom.core.doctor import fathom_command

            line = f"{fathom_command()} {shlex.join(self.command)}"
        else:
            line = shlex.join((self.program, *self.command))
        return " ".join(p for p in (env, line) if p)

    def blocked(self, cfg: FathomConfig, home: Path, cwd: Path) -> str | None:
        return self.needs(cfg, home, cwd) if self.needs else None


def _has_mail(cfg: FathomConfig, home: Path, cwd: Path) -> str | None:
    from fathom.core.mcp_config import load_mcp_config

    try:
        servers = load_mcp_config(home)
    except Exception:  # noqa: BLE001 - a broken mcp.json is the doctor's to report
        servers = {}
    if cfg.mail_capture.source or any("mail" in n for n in servers):
        return None
    return "no MCP server for mail is set up (Settings → MCP servers; name it mail)"


def _clone(cwd: Path) -> str | None:
    py = cwd / "pyproject.toml"
    if py.is_file() and 'name = "fathom"' in py.read_text(encoding="utf-8"):
        return None
    return "run it from your clone of the Fathom repository (cd ~/fathom)"


def _npx(cwd: Path) -> str | None:
    if shutil.which("npx") is None:
        return "npx is not installed (it comes with Node.js)"
    return _clone(cwd)


def _docker(cfg: FathomConfig, home: Path, cwd: Path) -> str | None:
    if shutil.which("docker") is None:
        return "docker is not installed"
    return _clone(cwd)


STEPS: tuple[Step, ...] = (
    Step(
        "doctor",
        "Setup check",
        "keys, models, vault, MCP servers and the web build are in place",
        ("doctor",),
        "nothing: no model call, nothing leaves the computer",
        "no line marked FAIL",
    ),
    Step(
        "connect",
        "Keys and servers answer",
        "each model provider accepts your key and knows the model id; each MCP "
        "server starts and lists its tools",
        ("doctor", "--connect"),
        "no tokens: it asks the provider about the model, and starts your MCP "
        "servers (which sign in to their services)",
        "no line marked FAIL; MCP servers list the tools you expect",
    ),
    Step(
        "ask",
        "First question",
        "a real model answers through Fathom, reading your wiki with its tools",
        ("ask", "In three sentences, what is in my wiki, and what changed last?"),
        "one short model turn (a few cents)",
        "an answer that names real pages from your vault; no error",
        model=True,
    ),
    Step(
        "daily-brief",
        "Daily brief routine",
        "a routine runs end to end: agents hand work to each other, tools ask "
        "when the policy says so, and the vault gets a commit",
        ("run", "daily-brief"),
        "a few model turns (usually under $0.50); may ask you to approve tool calls",
        "a brief that reads right; approval prompts where you expect them; "
        "a new commit in History",
        model=True,
    ),
    Step(
        "inbox",
        "Inbox routine",
        "the orchestrator hands mail to inbox-calendar; each email gets its own "
        "turn that files, asks and learns",
        ("run", "inbox"),
        "one model turn per new email; reads your mailbox; any send asks first",
        "emails filed to the right pages; drafted replies in Replies to review; "
        "nothing sent without your yes",
        model=True,
        needs=_has_mail,
    ),
    Step(
        "live-checks",
        "Live checks",
        "13 checks pass with the real model on a made-up vault: answers, agents "
        "working together, and nothing sent without a yes",
        ("run", "python", "tests/live"),
        "many model turns, at most $5 (it stops there); your vault is not touched",
        "every line says pass; the report it names shows what was seen",
        model=True,
        program="uv",
        needs=lambda cfg, home, cwd: _clone(cwd),
    ),
    Step(
        "browser-tools",
        "Browser control server",
        "the real chrome-devtools-mcp has the tool names and page formats Fathom "
        "expects, so web systems do not ask for everything",
        ("run", "pytest", "-m", "llm", "-q"),
        "no model call; npx downloads the server and it opens a hidden Chrome",
        "1 passed",
        program="uv",
        env=(("FATHOM_LIVE", "1"),),
        needs=lambda cfg, home, cwd: _npx(cwd),
    ),
    Step(
        "docker",
        "Docker image",
        "the image builds and its fathom runs",
        ("compose", "build"),
        "downloads base images (about 1 GB); no model call",
        "the build ends with the image named; then try docker compose run --rm "
        "fathom --help",
        program="docker",
        needs=_docker,
    ),
)


def step(step_id: str) -> Step:
    for s in STEPS:
        if s.id == step_id:
            return s
    raise KeyError(f"no step '{step_id}' (steps: {', '.join(s.id for s in STEPS)})")


# -- the record ---------------------------------------------------------------


def _path(home: Path) -> Path:
    return Path(home) / STATE_FILE


def load(home: Path) -> dict[str, dict[str, Any]]:
    """``{step id: {"outcome", "at", "exit", "note"}}``; missing or unreadable: empty."""
    try:
        data = json.loads(_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    steps = data.get("steps") if isinstance(data, dict) else None
    return {k: v for k, v in (steps or {}).items() if isinstance(v, dict)}


def record(
    home: Path,
    step_id: str,
    outcome: Outcome,
    *,
    exit_code: int | None = None,
    note: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {', '.join(OUTCOMES)}")
    step(step_id)  # a known step
    steps = load(home)
    entry = {
        "outcome": outcome,
        "at": (now or datetime.now()).isoformat(timespec="seconds"),
        "exit": exit_code,
        "note": " ".join(note.split())[:500],
    }
    steps[step_id] = entry
    path = _path(home)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"steps": steps}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)
    return entry


def reset(home: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        _path(home).unlink()


def report(home: Path) -> list[dict[str, Any]]:
    """Each step with its last outcome (or ``None``), in order."""
    steps = load(home)
    return [
        {
            "id": s.id,
            "title": s.title,
            "command": s.shown(),
            "model": s.model,
            **(steps.get(s.id) or {"outcome": None}),
        }
        for s in STEPS
    ]


def child_env(s: Step) -> dict[str, str]:
    return {**os.environ, **dict(s.env)}
