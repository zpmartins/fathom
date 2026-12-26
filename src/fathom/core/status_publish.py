"""Publish a status page to your team wiki (F-049).

An initiative, platform or community page becomes a short status report on
a page elsewhere: its RAG status with the reason and date, the goal, the
milestones, the ``## Status`` text, the scope and the decision log. Links
are made plain, ids and generated-block markers are dropped, and the
``## Facts``, ``## Working notes`` and any other section are left out, so
only the report leaves the vault.

Nothing is sent without the owner: **Publish status** on the page's dashboard
shows the exact text first, and **Publish** sends it (that press is the
approval). The first publish creates a page in the place named by
``publish_space:`` on the vault page (or the connection's default) and writes
the new page's id back as ``publish_page:``; later ones update that page.

No model is involved and Fathom knows no wiki or document tool by name
(ADR-0018): ``publish.source`` in ``config.yaml`` (Settings → Integrations →
Connections) names the MCP server, its tool that creates a page and its tool
that updates one; the body is Markdown. A tool set to Block in Settings → MCP
servers is not called. In dummy mode a dummy wiki,
``<home>/dummy-published.json``, keeps what was published.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from fathom.core.config import FathomConfig, load_config
from fathom.core.text import split_page
from fathom.core.vault import Vault

KINDS = ("initiative", "platform", "community")
SECTIONS = ("Status", "Goal", "Objectives", "Scope", "Decision log")
DUMMY_FILE = "dummy-published.json"
DUMMY_SERVER = "dummy wiki"
MAX_BODY = 60_000
NO_SOURCE = (
    "nowhere to publish to: pick an MCP server and its tools under Settings → "
    "Integrations → Connections → Status pages (publish.source in config.yaml)"
)
_LINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]")
_PROVENANCE_RE = re.compile(r"\s+—\s+\[\[[^\]]*#\^[a-z]-[a-z0-9]+\]\]")
_ID_RE = re.compile(r"\s\^[a-z]-[a-z0-9]{3,12}\b")
_MARKER_RE = re.compile(r"<!--.*?-->", re.DOTALL)
# Ids differ by tool: numbers, UUIDs, paths, addresses. One line, no spaces,
# quotes or backslashes, so it can be written as a quoted YAML string.
_PAGE_ID_RE = re.compile(r"[^\s\"\\\x00-\x1f\x7f]{1,300}")
_FILE_RE = re.compile(r"\s📎 \[\[[^\]]*\]\]")


class PublishError(Exception):
    """The page cannot be published, or the server refused it."""


@dataclass
class Report:
    page: str  # vault path
    title: str  # the published page's title
    body: str  # Markdown
    space: str | None
    publish_page: str | None  # set: update it; else create one in ``space``

    def target(self) -> str:
        if self.publish_page:
            return f"updates page {self.publish_page}"
        if self.space:
            return f"creates a page in {self.space}"
        return "no place for it: set publish_space on the page, or a default place in the connection"


def _plain(text: str) -> str:
    text = _MARKER_RE.sub("", text)
    text = _PROVENANCE_RE.sub("", text)
    text = _FILE_RE.sub("", text)
    text = _ID_RE.sub("", text)
    return _LINK_RE.sub(lambda m: (m[2] or m[1]).strip(), text)


def _sections(body: str) -> dict[str, str]:
    out: dict[str, str] = {}
    name, lines = None, []
    for line in body.splitlines():
        m = re.match(r"^## (.+?)\s*$", line)
        if m:
            if name is not None:
                out[name] = "\n".join(lines).strip()
            name, lines = m[1], []
        elif name is not None:
            lines.append(line)
    if name is not None:
        out[name] = "\n".join(lines).strip()
    return out


def _resolve(vault: Vault, page: str) -> Path:
    rel = page.strip().removeprefix("/vault/").lstrip("/")
    if not rel.endswith(".md"):
        for kind in KINDS:
            folder = "communities" if kind == "community" else f"{kind}s"
            cand = vault.root / "wiki" / folder / f"{rel}.md"
            if cand.is_file():
                return cand
    path = (vault.root / rel).resolve()
    if not path.is_relative_to(vault.root.resolve()) or not path.is_file():
        raise PublishError(f"no page {page!r}")
    return path


def build(vault: Vault, page: str, cfg_space: str | None = None, today: date | None = None) -> Report:
    """The report for a page, as it would be sent (nothing is sent)."""
    path = _resolve(vault, page)
    fm, body = split_page(path.read_text(encoding="utf-8"))
    kind = str(fm.get("type") or "")
    if kind not in KINDS:
        raise PublishError("only initiative, platform and community pages are published")
    title = str(fm.get("title") or path.stem)
    today = today or date.today()
    out = [f"# {title}: status", ""]
    status = str(fm.get("status") or "").strip()
    if status:
        bits = [f"**Status:** {status.capitalize()}"]
        if fm.get("status_date"):
            bits.append(f" (as of {fm['status_date']})")
        if fm.get("trend"):
            bits.append(f", trend {fm['trend']}")
        if fm.get("status_reason"):
            bits.append(f". {_plain(str(fm['status_reason']))}")
        out += ["".join(bits), ""]
    if fm.get("goal"):
        out += [f"**Goal:** {_plain(str(fm['goal']))}", ""]
    stones = [m for m in fm.get("milestones") or [] if isinstance(m, dict) and m.get("name")]
    if stones:
        out += ["## Milestones", "", "| Milestone | Date |", "| --- | --- |"]
        out += [f"| {_plain(str(m['name']))} | {m.get('date') or ''} |" for m in stones]
        out.append("")
    found = _sections(body)
    for name in SECTIONS:
        text = found.get(name, "").strip()
        if name == "Goal" and fm.get("goal"):
            continue
        if text:
            out += [f"## {name}", "", _plain(text).strip(), ""]
    out.append(f"_Published from Fathom on {today.isoformat()}._")
    text = "\n".join(out).strip() + "\n"
    if len(text) > MAX_BODY:
        text = text[:MAX_BODY] + "\n\n(cut to the first 60,000 characters)\n"
    space = str(fm.get("publish_space") or "").strip() or cfg_space
    cpage = str(fm.get("publish_page") or "").strip() or None
    return Report(
        page=path.relative_to(vault.root).as_posix(),
        title=f"{title}: status",
        body=text,
        space=space or None,
        publish_page=cpage,
    )


# -- where to publish -------------------------------------------------------------


def source(home: Path, cfg: FathomConfig | None = None) -> dict[str, Any] | None:
    from fathom.core import dummy

    if dummy.enabled():
        return {"server": DUMMY_SERVER, "space": "DUMMY"}
    cfg = cfg or load_config(Path(home))
    return cfg.publish.source.model_dump() if cfg.publish.source is not None else None


def _pick(item: Any, path: str | None) -> Any:
    for part in (path or "").split("."):
        if not part:
            continue
        if not isinstance(item, dict):
            return None
        item = item.get(part)
    return item


def preview(home: Path, page: str) -> tuple[Report, dict[str, Any] | None]:
    home = Path(home)
    cfg = load_config(home)
    spec = source(home, cfg)
    space = str(spec.get("space") or "").strip() if spec else ""
    return build(Vault(cfg.vault), page, space or None), spec


def publish(home: Path, page: str, expect: str | None = None) -> dict[str, Any]:
    """Send the report (only on the owner's press). ``expect`` is the body the
    owner saw: if the page changed since, nothing is sent. Raises
    ``PublishError``."""
    home = Path(home)
    cfg = load_config(home)
    report, spec = preview(home, page)
    if spec is None:
        raise PublishError(NO_SOURCE)
    if expect is not None and expect != report.body:
        raise PublishError("the page changed since the preview: look at it again")
    if not report.publish_page and not report.space:
        raise PublishError(report.target())
    vault = Vault(cfg.vault)
    if spec["server"] == DUMMY_SERVER:
        new_id = _dummy_publish(home, report)
    else:
        new_id = _call(home, cfg, spec, report)
    created = not report.publish_page and bool(new_id)
    if created:
        _remember(vault, report.page, str(new_id))
    return {
        "page": report.page,
        "publish_page": report.publish_page or new_id,
        "created": created,
        "result": ("created" if created else "updated") + f" page {report.publish_page or new_id}",
    }


def _call(home: Path, cfg: FathomConfig, spec: dict[str, Any], report: Report) -> str | None:
    from fathom.core.connections import blocked, fill
    from fathom.core.doctor import open_hub

    which = "update" if report.publish_page else "create"
    part = spec.get(which) or {}
    if not part.get("tool"):
        raise PublishError(f"the connection has no {which} tool")
    if blocked(home, spec["server"], part["tool"]):
        raise PublishError(f"{spec['server']}/{part['tool']} is set to Block in Settings → MCP servers")
    values = {
        "title": report.title,
        "body": report.body,
        "space": report.space or "",
        "page": report.publish_page or "",
    }
    with open_hub(home, cfg) as hub:
        text = hub.call_full(spec["server"], part["tool"], fill(dict(part.get("args") or {}), values), max_chars=50_000)
    if text.startswith("Error:"):
        raise PublishError(text.removeprefix("Error:").strip()[:300] or "the server refused it")
    if which == "update":
        return report.publish_page
    try:
        new_id = _pick(json.loads(text), part.get("id", "id"))
    except ValueError:
        new_id = None
    # The id goes into the page's front matter; one that cannot would make the
    # next publish create a second page.
    if not isinstance(new_id, (str, int)) or not _PAGE_ID_RE.fullmatch(str(new_id)):
        raise PublishError("the page was created but the reply did not say a usable id; set publish_page on the page by hand")
    return str(new_id)


def _remember(vault: Vault, page: str, page_id: str) -> None:
    """Write ``publish_page: "<id>"`` into the page's front matter and commit."""
    from fathom.core.derived import refresh_derived

    with vault.lock():
        vault.commit_owner_edits()
        path = vault.root / page
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---\n"):
            return
        end = text.find("\n---", 4)
        if end < 0:
            return
        head, rest = text[:end], text[end:]
        line = f'publish_page: "{page_id}"'
        if re.search(r"(?m)^publish_page:.*$", head):
            head = re.sub(r"(?m)^publish_page:.*$", line, head, count=1)
        else:
            head = head + "\n" + line
        path.write_text(head + rest, encoding="utf-8")
        refresh_derived(vault, {page})
        vault.commit(f"fathom: {Path(page).stem} published to page {page_id}")


def _dummy_publish(home: Path, report: Report) -> str:
    path = Path(home) / DUMMY_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    pid = report.publish_page or str(100000 + secrets.randbelow(900000))
    data[pid] = {
        "title": report.title,
        "space": report.space,
        "body": report.body,
        "at": datetime.now().isoformat(timespec="seconds"),
    }
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)
    return pid
