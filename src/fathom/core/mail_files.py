"""Attachments from captured mails (F-041).

With ``mail_capture.attachments: true``, the files on a captured mail are
kept in the vault as received files (F-020: ``raw/files/`` plus a source
page whose text is read without a model), and the capture links them:
``Review the quote 📎 [[2026-12-19-quote]]``. A file is linked to the
initiatives, platforms and communities the capture names ("in the guild
Data"); otherwise it is kept with no page and only the capture links it.

Only files of the allowed types (``mail_capture.attachment_types``), up to
``mail_capture.attachment_max_mb`` and at most ``MAX_FILES`` a mail, are
kept; pictures pasted into the mail's body (inline) are left out. Every file
left out says why, in the check's results.

Like the rest of mail capture, no model is involved: Fathom's own code calls
the mail server's tools that the source names under ``attachments:`` (one
that lists a mail's files, and the server's download tool under
``downloads:``), and the bytes never pass through a model. In dummy mode the files sit in
the dummy mailbox itself. A listing tool set to Block in Settings → MCP
servers is not called. The download tool is the one ``attach_file`` uses
(F-020): it is denied to agents, so that bytes go through Fathom's code and
not a model, and Fathom's own code calls it as ``attach_file`` does.

With the review queue on (F-039), the files wait in
``<home>/capture_files/<id>/`` and reach the vault only when the capture is
accepted; a rejected capture's files are deleted.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from fathom.core.vault import Vault

MAX_FILES = 5  # per mail
MAX_FILE_NOTES = 5  # in one result line
PENDING_DIR = "capture_files"
log = logging.getLogger("fathom.mail_files")

# The arguments of a call: (server, tool, args, max_chars) -> the reply text.
Call = Callable[[str, str, dict[str, Any], int], str]


class FilesError(Exception):
    """The files could not be listed or fetched (the capture goes on)."""


@dataclass
class MailFile:
    id: str
    name: str
    size: int | None = None
    inline: bool = False
    content: str | None = None  # base64, when the listing carries the bytes


@dataclass
class Kept:
    """What a mail's files came to: ``files`` to keep (name, bytes) and a
    note for each one left out."""

    files: list[tuple[str, bytes]]
    notes: list[str]


def _pick(item: Any, path: str | None) -> Any:
    if not path:
        return None
    for part in path.split("."):
        if not isinstance(item, dict):
            return None
        item = item.get(part)
    return item


def _fill(value: Any, values: dict[str, str]) -> Any:
    if isinstance(value, str):
        return re.sub(r"\{(\w+)\}", lambda m: values.get(m[1], m[0]), value)
    if isinstance(value, dict):
        return {k: _fill(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, values) for v in value]
    return value


def parse_files(items: Any, att: dict[str, Any]) -> list[MailFile]:
    """The files in a listing (a list of mappings), by the source's paths."""
    out = []
    for item in items if isinstance(items, list) else []:
        fid, name = _pick(item, att.get("id", "id")), _pick(item, att.get("name", "name"))
        if not isinstance(fid, str) or not fid or not isinstance(name, str):
            continue
        size = _pick(item, att.get("size"))
        content = _pick(item, att.get("bytes"))
        out.append(
            MailFile(
                id=fid,
                name=name.strip()[:200] or "file",
                size=size if isinstance(size, int) and size >= 0 else None,
                inline=_pick(item, att.get("inline")) is True,
                content=content if isinstance(content, str) else None,
            )
        )
    return out


def from_item(item: Any, spec: dict[str, Any]) -> tuple[bool | None, list[MailFile] | None]:
    """From one mail in the listing: ``(has files, the files if listed)``.
    ``None`` for what the listing does not say."""
    att = spec.get("attachments") or {}
    if att.get("from_item"):
        files = parse_files(_pick(item, att["from_item"]), att)
        return bool(files), files
    flag = _pick(item, spec.get("has_attachments"))
    return (flag if isinstance(flag, bool) else None), None


def _ext(name: str) -> str:
    return Path(name).suffix.lower().lstrip(".")


def choose(
    files: list[MailFile], types: list[str], max_bytes: int
) -> tuple[list[MailFile], list[str]]:
    """The files to fetch, and a note for each one left out."""
    keep, notes = [], []
    for f in files:
        if f.inline:
            continue  # a picture in the body (a signature logo), not a file
        if _ext(f.name) not in types:
            notes.append(f"{f.name} not kept: {_ext(f.name) or 'no'} file type is not allowed")
        elif f.size is not None and f.size > max_bytes:
            notes.append(f"{f.name} not kept: larger than {max_bytes // (1024 * 1024)} MB")
        elif len(keep) >= MAX_FILES:
            notes.append(f"{f.name} not kept: at most {MAX_FILES} files a mail")
        else:
            keep.append(f)
    return keep, notes


def _download_tool(home: Path, spec: dict[str, Any]) -> dict[str, str] | None:
    """``{tool, arg, content}``: the source's own, else the one under
    ``downloads:`` for the same server (F-020)."""
    att = spec.get("attachments") or {}
    own = att.get("download_tool")
    if isinstance(own, dict) and {"tool", "arg", "content"} <= set(own):
        return {k: str(own[k]) for k in ("tool", "arg", "content")}
    from fathom.core.connections import downloads

    try:
        return downloads(home).get(spec["server"])
    except Exception:  # noqa: BLE001 - a broken config is reported elsewhere
        return None


def gather(
    home: Path,
    spec: dict[str, Any],
    mail_id: str,
    listed: list[MailFile] | None,
    has: bool | None,
    types: list[str],
    max_bytes: int,
    call: Call | None,
    blocked: Callable[[str, str], bool],
) -> Kept:
    """List and fetch one mail's files. Never raises: a file that cannot be
    fetched is a note, and the capture goes on without it."""
    att = spec.get("attachments") or {}
    if has is False or not att:
        return Kept([], [])
    values = {"id": mail_id}
    if listed is None:
        tool = att.get("tool")
        if not tool or call is None:
            return Kept([], [])
        if blocked(spec["server"], tool):
            return Kept([], [f"files not listed: {spec['server']}/{tool} is set to Block"])
        try:
            text = call(spec["server"], tool, _fill(dict(att.get("args") or {}), values), 500_000)
            if text.startswith("Error:"):
                raise FilesError(text.removeprefix("Error:").strip())
            data = json.loads(text)
        except (FilesError, ValueError) as e:
            return Kept([], [f"files not listed: {str(e)[:200] or 'the reply is not JSON'}"])
        except Exception as e:  # noqa: BLE001 - the capture must go on
            return Kept([], [f"files not listed: {type(e).__name__}"])
        items = data if att.get("items", ".") == "." else _pick(data, att.get("items", "."))
        listed = parse_files(items, att)
    chosen, notes = choose(listed, types, max_bytes)
    kept: list[tuple[str, bytes]] = []
    dl = None
    for f in chosen:
        try:
            if f.content is not None:
                data = base64.b64decode(f.content, validate=True)
            else:
                dl = dl or _download_tool(home, spec)
                target = att.get("download")
                if dl is None or not target or call is None:
                    raise FilesError("no tool to download it")
                text = call(
                    spec["server"],
                    dl["tool"],
                    {dl["arg"]: _fill(str(target), {**values, "attachment": f.id})},
                    max_bytes * 4 // 3 + 10_000,
                )
                if text.startswith("Error:"):
                    raise FilesError(text.removeprefix("Error:").strip()[:200])
                data = base64.b64decode(json.loads(text)[dl["content"]], validate=True)
        except FilesError as e:
            notes.append(f"{f.name} not kept: {e}")
            continue
        except (ValueError, KeyError, TypeError, binascii.Error):
            notes.append(f"{f.name} not kept: the server did not return its bytes")
            continue
        except Exception as e:  # noqa: BLE001 - the capture must go on
            notes.append(f"{f.name} not kept: {type(e).__name__}")
            continue
        if not data:
            notes.append(f"{f.name} not kept: it is empty")
        elif len(data) > max_bytes:
            notes.append(f"{f.name} not kept: larger than {max_bytes // (1024 * 1024)} MB")
        else:
            kept.append((f.name, data))
    return Kept(kept, notes)


def files_note(count: int, notes: list[str], verb: str) -> str:
    """``; 2 files kept; x.exe not kept: …`` for a check's results (F-041)."""
    out = f"; {count} file{'s' if count != 1 else ''} {verb}" if count else ""
    return out + "".join(f"; {n}" for n in notes[:MAX_FILE_NOTES])


# -- into the vault -------------------------------------------------------------


def _pages(text: str, vault: Vault) -> dict[str, list[str]]:
    """The initiatives, platforms and communities the capture names."""
    from fathom.core.quick_capture import _group_tags

    out: dict[str, list[str]] = {"initiative": [], "platform": [], "community": []}
    for tag in _group_tags(text, vault):
        kind, _, stem = tag[1:].partition("/")
        out[kind].append(stem)
    return out


def keep(
    home: Path,
    vault: Vault,
    files: list[tuple[str, bytes]],
    text: str,
    sender: str,
    received: date,
) -> tuple[list[str], list[str]]:
    """Keep the files as received files (one commit each); ``(source page
    stems, notes)``. A file that cannot be kept is a note."""
    from fathom.core import attachments
    from fathom.core.redaction import secret_values

    pages = _pages(text, vault) if files else {}
    stems, notes = [], []
    for name, data in files:
        try:
            att = attachments.attach(
                vault,
                data,
                name,
                initiatives=pages["initiative"],
                platforms=pages["platform"],
                communities=pages["community"],
                note="Attached to a mail captured into Fathom.",
                sender=sender,
                received=received,
                source="email",
                secrets=secret_values(home),
                unlinked=True,
            )
        except attachments.AttachError as e:
            notes.append(f"{name} not kept: {e}")
            continue
        except Exception as e:  # noqa: BLE001 - the capture must go on
            log.warning("keeping a mail's file failed: %s", type(e).__name__)
            notes.append(f"{name} not kept: {type(e).__name__}")
            continue
        if att.stem not in stems:
            stems.append(att.stem)
    return stems, notes


def with_links(text: str, stems: list[str]) -> str:
    """The capture's text with a 📎 link to each kept file (the text is cut
    to make room under the capture limit)."""
    from fathom.core.quick_capture import MAX_TEXT

    links = "".join(f" 📎 [[{s}]]" for s in stems)
    return text[: max(0, MAX_TEXT - len(links))].rstrip() + links if links else text


# -- waiting for review (F-039) ---------------------------------------------------


def _pending(home: Path, item_id: str) -> Path:
    if not re.fullmatch(r"c-[0-9a-f]{4,32}", item_id):
        raise ValueError(f"bad capture id {item_id!r}")
    return Path(home) / PENDING_DIR / item_id


def hold(home: Path, item_id: str, files: list[tuple[str, bytes]]) -> list[str]:
    """Keep a waiting capture's files out of the vault until it is
    accepted; their names."""
    if not files:
        return []
    folder = _pending(home, item_id)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    names = []
    for n, (name, data) in enumerate(files):
        (folder / f"{n}.bin").write_bytes(data)
        names.append(name)
    (folder / "names.json").write_text(json.dumps(names), encoding="utf-8")
    return names


def held(home: Path, item_id: str) -> list[tuple[str, bytes]]:
    """The files a waiting capture holds (none if gone or unreadable)."""
    folder = _pending(home, item_id)
    try:
        names = json.loads((folder / "names.json").read_text(encoding="utf-8"))
        return [(str(name), (folder / f"{n}.bin").read_bytes()) for n, name in enumerate(names)]
    except (OSError, ValueError, TypeError):
        return []


def drop(home: Path, item_id: str) -> None:
    """Delete a waiting capture's files (accepted or rejected)."""
    shutil.rmtree(_pending(home, item_id), ignore_errors=True)
