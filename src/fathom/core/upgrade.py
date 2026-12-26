"""Bring a home written by Fathom 0.1.0 to the platform-independent settings.

0.1.0 shipped integrations for named services. They are gone (ADR-0018): the
MCP servers do the work, and ``config.yaml`` says which one does which job.
The ``fathom`` command runs :func:`run` first; when ``config.yaml`` still has
the old names it

- turns each old integration into the connections it stood for (which tool
  reads mail, moves an issue, ...). Its MCP servers, approval rules, secrets
  and agents stay as they are and are now simply yours;
- renames ``jira_todos:`` to ``issue_todos:`` and ``confluence:`` to
  ``publish:``, and the pages' ``confluence_space`` and ``confluence_page``
  to ``publish_space`` and ``publish_page`` (one vault commit);
- writes out the reply fields a mail source used to take by default;
- keeps the old file beside the new one, ``config.yaml.0.1.0``.

``config.yaml`` changes last, so an upgrade that stops half-way runs again.
A home with none of the old names is not touched. The old names live only
here and in ``resources/upgrade/from-0.1.0.yaml``; both can go once nobody
upgrades from 0.1.0.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import shutil
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

BACKUP = "config.yaml.0.1.0"
_SECTIONS = {"jira_todos": "issue_todos", "confluence": "publish"}
_PAGE_KEYS = re.compile(r"(?m)^confluence_(space|page):")
_FOLDERS = ("initiatives", "platforms", "communities")
# Where a 0.1.0 mail source looked when a field was left out.
_MAIL_DEFAULTS = {
    "items": "value",
    "id": "id",
    "subject": "subject",
    "from": "from.emailAddress.address",
    "received": "receivedDateTime",
    "body": "body.content",
}
_MAIL_REQUIRED = ("items", "id", "subject", "from")


def _old() -> dict[str, dict[str, Any]]:
    path = resources.files("fathom.resources") / "upgrade" / "from-0.1.0.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _read(home: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return {}  # missing, or load_config's to report
    return data if isinstance(data, dict) else {}


def _mail_source(data: dict[str, Any]) -> dict[str, Any] | None:
    mc = data.get("mail_capture")
    src = mc.get("source") if isinstance(mc, dict) else None
    return src if isinstance(src, dict) else None


def needed(home: Path) -> bool:
    """Whether ``config.yaml`` still has anything of 0.1.0's integrations."""
    data = _read(Path(home))
    src = _mail_source(data)
    return (
        any(k in data for k in _SECTIONS)
        or bool(set(data.get("plugins") or {}) & set(_old()))
        or (src is not None and any(k not in src for k in _MAIL_REQUIRED))
    )


def run(home: Path) -> list[str]:
    """Upgrade ``home`` if it needs it; what was done, one line each."""
    home = Path(home)
    if not needed(home):
        return []
    with (home / ".upgrade.lock").open("a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        if not needed(home):  # another fathom command just did it
            return []
        data = _read(home)
        old = _old()
        gone = [p for p in data.get("plugins") or {} if p in old]
        done = _pages(data)
        _agents(home, data, gone)
        _drafts(home)
        _state_file(home)
        if not (home / BACKUP).exists():
            shutil.copy2(home / "config.yaml", home / BACKUP)
        done += _config(home, {p: old[p] for p in gone})
        return [*done, f"the old settings are kept in {home / BACKUP}"]


def _config(home: Path, gone: dict[str, dict[str, Any]]) -> list[str]:
    from fathom.core.plugins import _fill
    from fathom.core.settings import _mapping, edit_config

    done: list[str] = []

    def change(data: Any) -> None:
        for before, after in _SECTIONS.items():
            if before in data:
                section = data.pop(before)
                if after not in data and section is not None:
                    data[after] = section
                done.append(f"{before}: is now {after}:")
        src = _mail_source(data)
        if src is not None and any(k not in src for k in _MAIL_REQUIRED):
            for k, v in _MAIL_DEFAULTS.items():
                src.setdefault(k, v)
            if isinstance(src.get("attachments"), dict):
                src["attachments"].setdefault("items", "value")
            done.append("mail_capture.source: now names every field of the reply")
        plugins = data.get("plugins") or {}
        for name, jobs in gone.items():
            values = {k: str(v) for k, v in (plugins.pop(name, None) or {}).items()}
            jobs = _fill(jobs, values)
            for job, section, key in (
                ("mail", "mail_capture", "source"),
                ("calendar", "mail_capture", "calendar"),
                ("issues", "issue_todos", "source"),
                ("publish", "publish", "source"),
            ):
                if job in jobs:  # what the owner chose already wins
                    sec = _mapping(data, section)
                    if sec.get(key) is None:
                        sec[key] = jobs[job]
            for d in jobs.get("downloads", []):
                have = data.setdefault("downloads", [])
                if d["server"] not in [h.get("server") for h in have]:
                    have.append(d)
            for k, v in jobs.get("drafts", {}).items():
                _mapping(data, "drafts").setdefault(k, v)
            done.append(
                f"the {name} integration is now your own MCP servers, rules and "
                "agents (Settings → Integrations → Connections shows their jobs)"
            )
            if "issues" in jobs and not values.get("cloud_id"):
                done.append(
                    "issue to-dos and status pages need your site's id: fill in cloudId in "
                    "the arguments under Connections → Issue tracker and Status pages"
                )
        if "plugins" in data and not data["plugins"]:
            del data["plugins"]

    edit_config(home, change)
    return done


def _pages(data: dict[str, Any]) -> list[str]:
    """Rename the publishing keys in the front matter of status pages."""
    from fathom.core.config import vault_from_env
    from fathom.core.vault import Vault

    root = vault_from_env() or Path(str(data.get("vault") or "~/Knowledge")).expanduser()

    def old_head(path: Path) -> tuple[str, str] | None:
        text = path.read_text(encoding="utf-8")
        end = text.find("\n---", 4)
        if not text.startswith("---\n") or end < 0 or not _PAGE_KEYS.search(text[:end]):
            return None
        return text[:end], text[end:]

    def found() -> list[Path]:
        return [
            p
            for folder in _FOLDERS
            for p in sorted((root / "wiki" / folder).glob("*.md"))
            if old_head(p)
        ]

    if not found():
        return []
    vault = Vault(root)
    with vault.lock():
        vault.commit_owner_edits()
        pages = found()
        for p in pages:
            head, rest = old_head(p) or ("", "")
            p.write_text(_PAGE_KEYS.sub(r"publish_\1:", head) + rest, encoding="utf-8")
        vault.commit("fathom: publishing keys renamed to publish_space and publish_page")
    return [f"{len(pages)} status page(s): publish_space and publish_page"]


def _agents(home: Path, data: dict[str, Any], gone: list[str]) -> None:
    """The old integrations' agents stay, as the owner's own."""
    from fathom.core.plugins import MARKER

    orch = data.get("orchestrator")
    dirs = (orch.get("agents_dirs") if isinstance(orch, dict) else None) or []
    for d in dirs:
        folder = Path(str(d)) if Path(str(d)).is_absolute() else home / str(d)
        for marker in folder.glob(f"*/{MARKER}"):
            if marker.read_text(encoding="utf-8").strip() not in gone:
                continue
            prompt = marker.parent / "prompt.md"
            with contextlib.suppress(OSError):
                text = prompt.read_text(encoding="utf-8")
                prompt.write_text(
                    text.replace('(channel "teams"', '(channel "chat"'), encoding="utf-8"
                )
            marker.unlink()


def _drafts(home: Path) -> None:
    from fathom.core.drafts import DRAFTS_DIR

    for p in (home / DRAFTS_DIR).glob("d-*.json"):
        with contextlib.suppress(OSError, ValueError, AttributeError):
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("channel") == "teams":
                d["channel"] = "chat"
                p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def _state_file(home: Path) -> None:
    from fathom.core.issue_todos import STATE_FILE

    before, after = home / "jira-todos.json", home / STATE_FILE
    if before.exists() and not after.exists():
        os.replace(before, after)
