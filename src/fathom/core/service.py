"""Run ``fathom serve`` as a login service, so Fathom is up whenever you are.

On macOS this is a launchd agent (``~/Library/LaunchAgents/<LABEL>.plist``,
loaded into your login session with ``launchctl bootstrap gui/<uid>``); on
Linux a systemd user unit (``~/.config/systemd/user/fathom.service``). Either
starts ``fathom serve`` at login, restarts it if it crashes (not when it is
stopped on purpose), and writes its output to ``<home>/logs/serve.log``.

The service runs this same Python (``sys.executable -m fathom serve``), so it
needs neither ``uv`` nor ``fathom`` on the PATH. It keeps the PATH of the shell
that installed it, because launchd starts agents with a bare PATH and MCP
servers need ``npx``, ``uvx`` or ``docker`` from Homebrew. Keys are not put in
the service file: ``fathom serve`` reads them from ``<home>/.env`` as usual.

Every outside command goes through :data:`RUN`, which tests replace.
"""

from __future__ import annotations

import os
import plistlib
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

LABEL = "com.fathom.serve"
UNIT = "fathom.service"
LOG = "serve.log"
# Variables the service keeps from the installing shell; never keys.
KEEP_ENV = ("PATH", "FATHOM_HOME", "LANG", "TZ")


def _run(argv: list[str]) -> tuple[int, str]:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return 127, f"{argv[0]} not found"
    return done.returncode, (done.stdout + done.stderr).strip()


# Tests replace these; RUN is the only place launchctl or systemctl is run.
RUN: Callable[[list[str]], tuple[int, str]] = _run
SLEEP: Callable[[float], None] = time.sleep


def kind() -> str | None:
    """``launchd`` on macOS, ``systemd`` on Linux, else None (not supported)."""
    if sys.platform == "darwin":
        return "launchd"
    if sys.platform.startswith("linux"):
        return "systemd"
    return None


def service_file(system: str) -> Path:
    if system == "launchd":
        return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    return Path.home() / ".config" / "systemd" / "user" / UNIT


def log_file(home: Path) -> Path:
    return Path(home) / "logs" / LOG


@dataclass
class Spec:
    """What the service runs."""

    home: Path
    host: str
    port: int
    dummy: bool = False
    python: str = field(default_factory=lambda: sys.executable)
    env: dict[str, str] = field(default_factory=dict)

    @property
    def argv(self) -> list[str]:
        out = [self.python, "-m", "fathom", "serve", "--host", self.host]
        out += ["--port", str(self.port)]
        return out + (["--dummy"] if self.dummy else [])

    def environment(self) -> dict[str, str]:
        env = {k: self.env[k] for k in KEEP_ENV if self.env.get(k)}
        env["FATHOM_HOME"] = str(self.home)
        env["PYTHONUNBUFFERED"] = "1"  # log lines appear as they happen
        return env


def spec_for(home: Path, host: str, port: int, dummy: bool = False) -> Spec:
    return Spec(Path(home).expanduser().resolve(), host, port, dummy, env=dict(os.environ))


def render(system: str, spec: Spec) -> str:
    """The service file's text."""
    log = str(log_file(spec.home))
    if system == "launchd":
        data = {
            "Label": LABEL,
            "ProgramArguments": spec.argv,
            "EnvironmentVariables": spec.environment(),
            "WorkingDirectory": str(spec.home),
            "RunAtLoad": True,
            # Restart after a crash, not after a clean stop.
            "KeepAlive": {"SuccessfulExit": False},
            # A config error would otherwise restart it every 10 seconds.
            "ThrottleInterval": 30,
            "ProcessType": "Interactive",
            "StandardOutPath": log,
            "StandardErrorPath": log,
        }
        return plistlib.dumps(data, sort_keys=False).decode()
    env = "\n".join(
        f'Environment="{k}={_unit_escape(v)}"' for k, v in spec.environment().items()
    )
    cmd = " ".join(_unit_quote(a) for a in spec.argv)
    return (
        "[Unit]\n"
        "Description=Fathom (routines and web UI)\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        f"ExecStart={cmd}\n"
        f"WorkingDirectory={_unit_path(str(spec.home))}\n"
        f"{env}\n"
        "Restart=on-failure\n"
        "RestartSec=30\n"
        f"StandardOutput=append:{_unit_path(log)}\n"
        f"StandardError=append:{_unit_path(log)}\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def _unit_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")


def _unit_path(value: str) -> str:
    """A path setting (``WorkingDirectory=``, ``append:``) is taken as it is:
    quotes would become part of the path, so only ``%`` is escaped."""
    return value.replace("%", "%%")


def _unit_quote(value: str) -> str:
    if value and not any(c in value for c in ' "\\%\t'):
        return value
    return f'"{_unit_escape(value)}"'


def _domain() -> str:
    return f"gui/{os.getuid()}"


@dataclass
class Status:
    system: str | None
    installed: bool
    running: bool
    path: Path | None
    detail: str = ""


def status(system: str | None = None) -> Status:
    system = system or kind()
    if system is None:
        return Status(None, False, False, None, "not supported on this system")
    path = service_file(system)
    if not path.is_file():
        return Status(system, False, False, path)
    if system == "launchd":
        code, out = RUN(["launchctl", "print", f"{_domain()}/{LABEL}"])
        running = code == 0 and "state = running" in out
        loaded = code == 0
    else:
        code, out = RUN(["systemctl", "--user", "is-active", UNIT])
        running = code == 0 and out.strip() == "active"
        loaded = True
    detail = "running" if running else ("loaded, not running" if loaded else "not loaded")
    return Status(system, True, running, path, detail)


def install(spec: Spec, system: str | None = None) -> tuple[Path, list[str]]:
    """Write the service file and start it; returns the path and what was done.

    Raises RuntimeError with the tool's message if it cannot be started."""
    system = system or kind()
    if system is None:
        raise RuntimeError("a login service needs macOS (launchd) or Linux (systemd)")
    path = service_file(system)
    log_file(spec.home).parent.mkdir(parents=True, exist_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    done: list[str] = []
    if system == "launchd":
        # Unload an older copy first; it is fine if none is loaded.
        RUN(["launchctl", "bootout", f"{_domain()}/{LABEL}"])
        path.write_text(render(system, spec))
        done.append(f"wrote {path}")
        # Right after a bootout launchd may still be stopping the old copy
        # ("Bootstrap failed: 5: Input/output error"): try again shortly.
        for attempt in range(4):
            code, out = RUN(["launchctl", "bootstrap", _domain(), str(path)])
            if code == 0:
                break
            if attempt < 3:
                SLEEP(1.0)
        if code != 0:
            raise RuntimeError(f"launchctl could not start it: {out or code}")
        done.append(f"started {LABEL} (launchctl bootstrap {_domain()})")
        return path, done
    path.write_text(render(system, spec))
    done.append(f"wrote {path}")
    for argv in (
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "--now", UNIT],
        ["systemctl", "--user", "restart", UNIT],
    ):
        code, out = RUN(argv)
        if code != 0:
            raise RuntimeError(f"{' '.join(argv)} failed: {out or code}")
    done.append(f"started {UNIT} (systemctl --user enable --now)")
    return path, done


def uninstall(system: str | None = None) -> list[str]:
    """Stop the service and remove its file; returns what was done."""
    system = system or kind()
    if system is None:
        return []
    path = service_file(system)
    done: list[str] = []
    if system == "launchd":
        code, _ = RUN(["launchctl", "bootout", f"{_domain()}/{LABEL}"])
        if code == 0:
            done.append(f"stopped {LABEL}")
    else:
        code, _ = RUN(["systemctl", "--user", "disable", "--now", UNIT])
        if code == 0:
            done.append(f"stopped {UNIT}")
    if path.is_file():
        path.unlink()
        done.append(f"removed {path}")
        if system == "systemd":
            RUN(["systemctl", "--user", "daemon-reload"])
    return done


def restart(system: str | None = None) -> None:
    system = system or kind()
    if system == "launchd":
        argv = ["launchctl", "kickstart", "-k", f"{_domain()}/{LABEL}"]
    elif system == "systemd":
        argv = ["systemctl", "--user", "restart", UNIT]
    else:
        raise RuntimeError("a login service needs macOS (launchd) or Linux (systemd)")
    code, out = RUN(argv)
    if code != 0:
        raise RuntimeError(f"could not restart it: {out or code}")


def tail(home: Path, lines: int = 40) -> list[str]:
    path = log_file(home)
    if not path.is_file():
        return []
    with path.open("rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - 64_000))
        text = f.read().decode(errors="replace")
    return text.splitlines()[-lines:]
