"""Back the vault up to a git remote: on demand and on a schedule.

``config.yaml``::

    backup:
      remote: git@github.com:me/knowledge-backup.git   # or https://..., or a folder
      branch: main
      auth_env: GITHUB_TOKEN       # HTTPS only: a secret with a token (never in the URL)
      schedule: "0 3 * * *"        # the default; fathom serve runs it
      enabled: true

A backup first commits the owner's own uncommitted edits (open meeting
captures stay out, as in every commit), then pushes that commit to
``refs/heads/<branch>`` on the remote. It never force-pushes: when the remote
branch has commits the vault lacks, the push is refused and reported. The
remote is passed on the command line, so nothing is added to the vault's git
config, and an HTTPS token reaches git only through ``GIT_ASKPASS`` (never on
a command line or on disk). git never prompts: a missing credential fails.

Each attempt appends one JSON line to ``<home>/backup.log``. A failed
scheduled backup sends a notice when ``notify:`` is set (once a day). The
owner's edits are committed even when the push then fails: they are in the
vault's history either way, and the next backup pushes them.
"""

from __future__ import annotations

import json
import logging
import os
import re
import stat
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

from fathom.core.config import BackupCfg, load_config
from fathom.core.secrets import Secrets
from fathom.core.vault import Vault

LOG_FILE = "backup.log"
TIMEOUT_S = 300
JOB_ID = "fathom:backup"
NOTICE_NAME = JOB_ID  # no routine file can have this name (notify state key)
log = logging.getLogger("fathom.backup")

_ASKPASS = """#!/bin/sh
case "$1" in
  Username*|username*) printf '%s\\n' "$FATHOM_GIT_USER" ;;
  *) printf '%s\\n' "$FATHOM_GIT_PASS" ;;
esac
"""


class BackupError(Exception):
    """A backup that could not be made (no remote, git refused, ...)."""


@dataclass(frozen=True)
class BackupResult:
    ok: bool
    commit: str | None
    detail: str
    at: str = ""


def display_remote(remote: str | None) -> str | None:
    """The remote without any user part (``https://user@host`` -> ``https://host``)."""
    if not remote:
        return remote
    return re.sub(r"^([a-z][a-z0-9+.-]*://)[^/@]*@", r"\1", remote, flags=re.IGNORECASE)


def _mask(home: Path, text: str) -> str:
    from fathom.core.redaction import redactor_for, secret_values

    text = re.sub(r"([a-z][a-z0-9+.-]*://)[^/@\s]*@", r"\1", text, flags=re.IGNORECASE)
    return redactor_for(secret_values(home))(text)


def _log(home: Path, result: BackupResult) -> None:
    with (Path(home) / LOG_FILE).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(asdict(result), ensure_ascii=False) + "\n")


def history(home: Path, limit: int = 10) -> list[dict]:
    """The latest ``limit`` attempts, newest first."""
    path = Path(home) / LOG_FILE
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out[-limit:][::-1]


def _own_ssh_setup(vault: Vault, env: dict[str, str]) -> bool:
    """Whether the user set how git runs ssh (``GIT_SSH*`` or core.sshCommand)."""
    if env.get("GIT_SSH_COMMAND") or env.get("GIT_SSH"):
        return True
    res = subprocess.run(
        ["git", "config", "--get", "core.sshCommand"],
        cwd=vault.root,
        capture_output=True,
        text=True,
        check=False,
    )
    return bool(res.stdout.strip())


def _push(
    vault: Vault, cfg: BackupCfg, secrets: Secrets, home: Path, commit: str
) -> str:
    """Run ``git push``; return its output. Raises BackupError."""
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GCM_INTERACTIVE": "never",
    }
    if not _own_ssh_setup(vault, env):
        env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"  # never ask for a passphrase
    askpass: Path | None = None
    if cfg.auth_env:
        token = secrets.get(cfg.auth_env)
        if not token:
            raise BackupError(
                f"{cfg.auth_env} is not set (fathom secret set {cfg.auth_env})"
            )
        fd, name = tempfile.mkstemp(prefix=".askpass-", suffix=".sh", dir=home)
        askpass = Path(name)
        with os.fdopen(fd, "w") as fh:
            fh.write(_ASKPASS)
        askpass.chmod(stat.S_IRWXU)
        env |= {
            "GIT_ASKPASS": str(askpass),
            "FATHOM_GIT_USER": cfg.username,
            "FATHOM_GIT_PASS": token,
        }
    try:
        res = subprocess.run(
            [
                "git",
                "-c",
                "credential.helper=",
                "-c",
                "protocol.ext.allow=never",
                "push",
                "--porcelain",
                os.path.expanduser(cfg.remote or ""),
                f"{commit}:refs/heads/{cfg.branch}",
            ],
            cwd=vault.root,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise BackupError(f"git push took longer than {TIMEOUT_S} s") from None
    finally:
        if askpass is not None:
            askpass.unlink(missing_ok=True)
    out = (res.stdout + "\n" + res.stderr).strip()
    if res.returncode != 0:
        if "[rejected]" in out or "non-fast-forward" in out or "fetch first" in out:
            raise BackupError(
                f"the remote branch {cfg.branch} has commits the vault does not; "
                "Fathom never force-pushes. Back up to another branch, or merge "
                "the remote's commits into the vault by hand."
            )
        # With --porcelain, the server's reason for refusing a ref is on stdout.
        refused = re.search(r"\[remote rejected\] \((.+?)\)", res.stdout)
        if refused:
            raise BackupError(f"the remote refused the push: {refused.group(1)}")
        last = [ln for ln in res.stderr.strip().splitlines() if ln.strip()]
        raise BackupError(f"git push failed: {last[-1] if last else 'no output'}")
    return out


def run_backup(home: Path) -> BackupResult:
    """Back up now; log the attempt. Raises BackupError (also logged)."""
    home = Path(home)
    cfg = load_config(home)
    b = cfg.backup
    at = datetime.now().astimezone().isoformat(timespec="seconds")
    if not b.remote:
        raise BackupError("no backup remote; set backup.remote in config.yaml")
    vault = Vault(cfg.vault)
    commit = None
    try:
        with vault.lock():
            vault.commit_owner_edits()  # the backup holds what you see
            commit = vault.head()
        if commit is None:
            raise BackupError("the vault has no commits yet")
        # Push the commit just taken, outside the lock: a slow network must
        # not hold up the agents' writes.
        out = _push(vault, b, Secrets(home), home, commit)
        detail = (
            f"{b.branch} already up to date"
            if "[up to date]" in out
            else f"pushed {commit[:7]} to {b.branch}"
        )
        result = BackupResult(True, commit, detail, at)
    except BackupError as e:
        result = BackupResult(False, commit, _mask(home, str(e)), at)
        _log(home, result)
        raise BackupError(result.detail) from None
    except Exception as e:  # noqa: BLE001 - git missing, lock trouble; logged and re-raised
        result = BackupResult(
            False, commit, _mask(home, f"{type(e).__name__}: {e}"), at
        )
        _log(home, result)
        raise BackupError(result.detail) from None
    _log(home, result)
    return result


def scheduled_backup(home: Path) -> None:
    """What the scheduler runs: back up, notify on failure, never raise."""
    from fathom.core import notify

    try:
        run_backup(home)
    except Exception as e:  # noqa: BLE001 - logged in backup.log already
        log.warning("backup failed: %s", e)
        notify.announce(
            home, NOTICE_NAME, "error", f"backup-{date.today().isoformat()}"
        )


def wanted_schedule(cfg) -> str | None:
    """The cron schedule the scheduler should run backups on, if any."""
    b = cfg.backup
    return b.schedule if b.remote and b.enabled and b.schedule else None
