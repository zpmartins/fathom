"""Meeting notes: transcript readers and a deterministic gap check.

``meeting_gaps`` never calls a model. It lists what is still missing from a
meeting page so the orchestrator can ask the owner (at most 3 questions per
``ask_user`` call) until the page is complete.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fathom.core.text import fold, link_name, split_page
from fathom.core.vault import Vault

MEETING_SECTIONS = (
    "Summary",
    "Decisions",
    "Discussion by topic",
    "Action items",
    "Open questions",
    "My notes",
)
TRANSCRIPT_EXTS = (".vtt", ".txt", ".docx")

_VOICE_RE = re.compile(r"^<v(?:\.[^\s>]*)?\s+([^>]+)>(.*?)(?:</v>)?\s*$")
_CUE_RE = re.compile(
    r"^\s*((?:\d+:)?\d{1,2}:\d{2}(?:[.,]\d+)?)\s+-->\s+(?:\d+:)?\d{1,2}:\d{2}(?:[.,]\d+)?"
)
_NAME_TIME_RE = re.compile(r"^(?P<name>\S.*?)\s{2,}(?P<at>\d{1,2}:\d{2}(?::\d{2})?)\s*$")
_SPEAKER_RE = re.compile(r"^(?P<name>[^\W\d_][^:\[\]]{0,59}?):\s+(?P<text>\S.*)$")
_CAPTURE_LINE_RE = re.compile(r"^- \[\d{2}:\d{2}:\d{2}\] \S")
_DISCUSSION_RE = re.compile(
    r"^[-*]\s+\[\[[^\]]+\]\]:\s.*\((confirmed|inferred|unconfirmed)\)\s*$"
)
_SPEAKER_PREFIX_RE = re.compile(r"^[-*]\s+\[\[[^\]]+\]\]:\s")
_TASK_RE = re.compile(r"^\s*- \[[ xX]\] ")
_DUE_RE = re.compile(r"📅 \d{4}-\d{2}-\d{2}")
_OWNER_RE = re.compile(r"👤 \[\[[^\]]+\]\]")
_UNCONFIRMED_TAG_RE = re.compile(r"(?:^|\s)#unconfirmed(?:\s|$)")


@dataclass
class Utterance:
    speaker: str
    text: str
    at: str


def _vtt_time(raw: str) -> str:
    base = re.split(r"[.,]", raw, maxsplit=1)[0]
    parts = base.split(":")
    if len(parts) == 2:
        parts.insert(0, "00")
    return ":".join(p.zfill(2) for p in parts)


def _parse_vtt(text: str) -> list[Utterance]:
    out: list[Utterance] = []
    at = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
            continue
        cue = _CUE_RE.match(line)
        if cue:
            at = _vtt_time(cue.group(1))
            continue
        if re.fullmatch(r"\d+", line):  # cue identifier
            continue
        voice = _VOICE_RE.match(line)
        if voice:
            out.append(Utterance(voice.group(1).strip(), voice.group(2).strip(), at))
        elif out:
            more = re.sub(r"</?[a-zA-Z][^>]*>", "", line).strip()
            out[-1].text = f"{out[-1].text} {more}".strip()
    return out


def _parse_txt(text: str) -> list[Utterance]:
    out: list[Utterance] = []
    awaiting_text = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if awaiting_text:
            out[-1].text = line
            awaiting_text = False
            continue
        stamped = _NAME_TIME_RE.match(line)
        if stamped:
            out.append(Utterance(stamped.group("name").strip(), "", stamped.group("at")))
            awaiting_text = True
            continue
        speaker = _SPEAKER_RE.match(line)
        if speaker and len(speaker.group("name").split()) <= 6:
            out.append(
                Utterance(speaker.group("name").strip(), speaker.group("text"), "")
            )
        elif out:
            out[-1].text = f"{out[-1].text} {line}".strip()
    return out


def read_transcript(path: Path) -> list[Utterance]:
    """Parse a ``.vtt``, ``.txt`` or ``.docx`` transcript into utterances."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext not in TRANSCRIPT_EXTS:
        raise ValueError(
            f"unsupported transcript type '{path.suffix}' "
            f"(use {', '.join(TRANSCRIPT_EXTS)})"
        )
    if ext == ".docx":
        from docx import Document

        text = "\n".join(p.text for p in Document(str(path)).paragraphs)
        return _parse_txt(text)
    text = path.read_text(encoding="utf-8", errors="replace")
    return _parse_vtt(text) if ext == ".vtt" else _parse_txt(text)


# -- gaps -------------------------------------------------------------------


def _nested_name(value: Any) -> str | None:
    """``capture: [[x]]`` unquoted parses as ``[['x']]``; recover ``x``."""
    while isinstance(value, list) and value:
        value = value[0]
    return value if isinstance(value, str) and value.strip() else None


def _sections(body: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in body.splitlines():
        m = re.match(r"^##[ \t]+(.+?)[ \t]*$", line)
        if m:
            current = m.group(1)
            sections.setdefault(current, [])  # pyright: ignore[reportArgumentType] (set from the heading match)
        elif current is not None:
            sections[current].append(line)
    return sections


def _page_stem(page: str) -> str:
    ref = page.strip().removeprefix("/vault/").removeprefix("wiki/")
    ref = ref.removeprefix("meetings/")
    return ref.removesuffix(".md")


def _find_capture(vault: Vault, target: str) -> Path | None:
    directory = vault.root / "raw" / "meetings"
    if not directory.is_dir():
        return None
    for p in sorted(directory.glob("*.md")):
        if fold(p.name.removesuffix(".md")) == target:
            return p
    return None


def meeting_gaps(vault: Vault, page: str) -> list[str]:
    stem = _page_stem(page)
    path = vault.root / "wiki" / "meetings" / f"{stem}.md"
    if not path.is_file():
        return [f"meeting page wiki/meetings/{stem}.md does not exist"]
    fm, body = split_page(path.read_text(encoding="utf-8", errors="replace"))
    gaps: list[str] = []
    draft = str(fm.get("status", "")).strip().lower() == "draft"

    if fm.get("type") != "meeting":
        gaps.append("frontmatter `type` must be `meeting`")
    if not fm.get("date"):
        gaps.append("frontmatter `date` is missing")
    attendees = fm.get("attendees")
    if not attendees:
        gaps.append("frontmatter `attendees` is missing or empty")
    capture_ref = _nested_name(fm.get("capture"))
    capture_link = None
    if capture_ref is not None:
        capture_link = link_name(capture_ref) if "[[" in capture_ref else None
    if capture_link is None:
        gaps.append("frontmatter `capture` must be a [[link]] to the raw capture")

    sections = _sections(body)
    for heading in MEETING_SECTIONS:
        if heading not in sections:
            gaps.append(f"missing section `## {heading}`")

    for line in sections.get("Discussion by topic", []):
        if not re.match(r"^[-*]\s", line):
            continue
        text = line.strip()
        short = text[:80]
        if _SPEAKER_PREFIX_RE.match(text):
            m = _DISCUSSION_RE.match(text)
            if not m:
                gaps.append(
                    f"discussion bullet needs (confirmed), (inferred) or (unconfirmed): {short}"
                )
            elif m.group(1) == "inferred" and draft:
                gaps.append(
                    f"speaker is only inferred, confirm it with the owner: {short}"
                )
        elif text.endswith("(unconfirmed)"):
            continue
        elif text.endswith("(no speaker)"):
            gaps.append(
                f"no speaker: ask who said it, or mark it (unconfirmed): {short}"
            )
        else:
            gaps.append(
                f"discussion bullet needs `[[Name]]:` and a marker, or (no speaker): {short}"
            )

    for line in sections.get("Action items", []):
        if not _TASK_RE.match(line) or _UNCONFIRMED_TAG_RE.search(line):
            continue
        missing = [
            n
            for n, rx in (("owner", _OWNER_RE), ("due date", _DUE_RE))
            if not rx.search(line)
        ]
        if missing:
            gaps.append(
                f"action item lacks {' and '.join(missing)} (or tag it #unconfirmed): {line.strip()[:80]}"
            )

    if capture_link is not None:
        cap_path = _find_capture(vault, capture_link)
        if cap_path is None:
            gaps.append(
                f"capture [[{capture_link}]] was not found in raw/meetings/, "
                "so My notes cannot be checked"
            )
        else:
            _, cap_body = split_page(
                cap_path.read_text(encoding="utf-8", errors="replace")
            )
            notes = {ln.rstrip() for ln in sections.get("My notes", [])}
            for ln in cap_body.splitlines():
                if _CAPTURE_LINE_RE.match(ln) and ln.rstrip() not in notes:
                    gaps.append(
                        f"My notes is missing the capture line verbatim: {ln.rstrip()}"
                    )
    return gaps
