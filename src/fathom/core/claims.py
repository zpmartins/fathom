"""Facts with provenance and time (F-025): claim lines, their checks, and "as of".

A claim is a list line on any wiki page that ends with a stable id::

    - Storage spend is 34% over budget [[cirrus-q4-invoice-summary]] 📅 2026-12-11 ^c-7f3k

It says one fact, links the source it comes from (a source page, a meeting
page or a raw file), and gives the date the fact was true as of (📅). When a
newer fact replaces it, the old line is struck through and points to the new
one, so the history stays readable and nothing is deleted::

    - ~~Storage spend is 20% over budget~~ [[q3-invoice]] 📅 2026-10-02 (superseded by c-7f3k) ^c-1a2b

This follows the bi-temporal idea of Zep / Graphiti: a fact has the time it
was true and is invalidated, not erased. Everything here is read from the
pages with no model: claims with no source or no date, claims older than
``STALE_DAYS``, claims a newer source on the same subject may have changed,
pairs that look like the same fact with different numbers (candidates for a
contradiction, for an agent or the owner to judge), and broken supersede
links. ``claims_as_of`` answers "what did the wiki hold on day X".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import PurePosixPath

from fathom.core.health import as_day
from fathom.core.text import fold, split_page, wikilinks
from fathom.core.vault import Vault

STALE_DAYS = 180
# Words a newer source must share with a fact to be worth a look.
NEWER_SHARED_WORDS = 3
CLAIM_RE = re.compile(
    r"^(?P<indent>[ \t]*)- (?!\[[ xX]\] )(?P<body>.*?)\s+\^c-(?P<id>[a-z0-9]{4,12})\s*$"
)
_DATE_RE = re.compile(r"📅 (\d{4}-\d{2}-\d{2})")
_SUPERSEDED_RE = re.compile(r"\(superseded by c-([a-z0-9]{4,12})\)")
_STRUCK_RE = re.compile(r"^~~(.+?)~~")
_LINK_RE = re.compile(r"\[\[[^\]]*\]\]")
_TRAILING_LINKS_RE = re.compile(r"(?:[\s,;()]*\[\[[^\]]*\]\])+[\s,;()]*$")
_FENCE_RE = re.compile(r"^(`{3,}|~{3,})")
_BLOCK_START_RE = re.compile(r"<!-- ([A-Za-z0-9_-]+):start -->")
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_WORD_RE = re.compile(r"[^\W\d_]{3,}", re.UNICODE)
_EVIDENCE = ("wiki/sources/", "wiki/meetings/", "wiki/code/")
# Words too common to say two claims are about the same thing.
_COMMON_WORDS = """the and for with from that this was were are has have had its
our not but per over under about into than then now new old all any each one
two three four five more less"""
_COMMON = {fold(w) for w in _COMMON_WORDS.split()}


@dataclass
class Claim:
    id: str
    page: str  # vault-relative path
    line_no: int
    text: str  # the fact, without the struck marks, links, date or id
    sources: list[str]  # every [[link]] on the line, as written
    as_of: date | None
    superseded: bool
    superseded_by: str | None
    raw: str = field(repr=False, default="")

    @property
    def stem(self) -> str:
        return PurePosixPath(self.page).stem

    @property
    def current(self) -> bool:
        return not self.superseded

    def as_json(self) -> dict:
        return {
            "id": self.id,
            "page": self.page,
            "line": self.line_no,
            "text": self.text,
            "sources": self.sources,
            "as_of": self.as_of.isoformat() if self.as_of else None,
            "superseded": self.superseded,
            "superseded_by": self.superseded_by,
        }


def parse_claim(line: str, page: str = "", line_no: int = 0) -> Claim | None:
    """The claim on ``line``, or ``None``. Task lines (``- [ ]``) are never claims."""
    m = CLAIM_RE.match(line.rstrip("\r\n"))
    if not m:
        return None
    body = m["body"].strip()
    as_of: date | None = None
    dm = _DATE_RE.search(body)
    if dm:
        try:
            as_of = date.fromisoformat(dm[1])
        except ValueError:
            as_of = None
    sm = _SUPERSEDED_RE.search(body)
    struck = _STRUCK_RE.match(body)
    text = struck[1] if struck else body
    text = _SUPERSEDED_RE.sub("", _DATE_RE.sub("", text)).strip()
    # the sources cited after the fact are not part of it; a link inside the
    # sentence reads as its label
    text = _TRAILING_LINKS_RE.sub("", text)
    text = re.sub(r"\s+", " ", _LINK_RE.sub(lambda x: _label(x[0]), text)).strip()
    return Claim(
        id=m["id"],
        page=page,
        line_no=line_no,
        text=text,
        sources=wikilinks(body),
        as_of=as_of,
        superseded=bool(struck or sm),
        superseded_by=sm[1] if sm else None,
        raw=line.rstrip("\r\n"),
    )


def _label(link: str) -> str:
    """``[[a|b]]`` -> ``b``; ``[[a]]`` -> ``a``: what a reader sees."""
    inner = link[2:-2]
    return inner.split("|", 1)[1] if "|" in inner else inner.split("#", 1)[0]


def parse_claims(text: str, page: str = "") -> list[Claim]:
    """Claim lines in ``text``, leaving out code fences and generated blocks."""
    out: list[Claim] = []
    fence: str | None = None  # the fence that opened the code block we are in
    block: str | None = None  # the generated block we are in
    for n, line in enumerate(text.split("\n"), start=1):
        stripped = line.strip()
        if fence is not None:
            if stripped.startswith(fence):
                fence = None
            continue
        if block is not None:
            if f"<!-- {block}:end -->" in line:
                block = None
            continue
        if fm := _FENCE_RE.match(stripped):
            fence = fm[1]
            continue
        if (bm := _BLOCK_START_RE.search(line)) and f"<!-- {bm[1]}:end -->" not in line:
            block = bm[1]
            continue
        if "^c-" in line and (c := parse_claim(line, page, n)):
            out.append(c)
    return out


def _pages(vault: Vault) -> dict[str, str]:
    wiki = vault.root / "wiki"
    out: dict[str, str] = {}
    if not wiki.is_dir():
        return out
    for p in sorted(wiki.rglob("*.md")):
        try:
            out[p.relative_to(vault.root).as_posix()] = p.read_text(
                encoding="utf-8", errors="replace"
            )
        except OSError:
            continue
    return out


def scan_claims(vault: Vault) -> list[Claim]:
    """Every claim line in ``wiki/``."""
    claims: list[Claim] = []
    for rel, text in _pages(vault).items():
        claims.extend(parse_claims(text, rel))
    return claims


def evidence_date(fm: dict) -> date | None:
    """When a source, meeting or code page says what it says.

    Its ``date``, else ``committed`` (a page read from a repository: the
    last commit that changed it, not the day it was read), else ``created``.

    Not ``updated``: editing a source page later does not make what it says
    newer.
    """
    for key in ("date", "committed", "created"):
        if (day := as_day(fm.get(key))) is not None:
            return day
    return None


def _words(text: str) -> set[str]:
    return {w for w in (fold(x) for x in _WORD_RE.findall(text)) if w not in _COMMON}


def _numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in _NUMBER_RE.findall(text)}


def _similar(a: Claim, b: Claim) -> bool:
    """The same kind of fact (most words shared) with different numbers."""
    wa, wb = _words(a.text), _words(b.text)
    if len(wa) < 2 or len(wb) < 2:
        return False
    overlap = len(wa & wb) / len(wa | wb)
    na, nb = _numbers(a.text), _numbers(b.text)
    return overlap >= 0.5 and bool(na) and bool(nb) and na != nb


@dataclass
class Finding:
    kind: str  # no-source | no-date | old | newer-source | conflict | broken-supersede | duplicate-id
    claim: Claim
    note: str
    other: Claim | None = None

    def as_json(self) -> dict:
        out = {"kind": self.kind, "note": self.note, "claim": self.claim.as_json()}
        if self.other is not None:
            out["other"] = self.other.as_json()
        return out


KINDS = {
    "no-source": "Facts with no source",
    "no-date": "Facts with no date",
    "old": f"Facts older than {STALE_DAYS} days",
    "newer-source": "Facts a newer source may have changed",
    "conflict": "Facts that may contradict each other",
    "broken-supersede": "Broken 'superseded by' links",
    "duplicate-id": "Claim ids used twice",
}


def _resolver(texts: dict[str, str]) -> dict[str, str]:
    """Folded file name or title -> vault-relative path."""
    names: dict[str, str] = {}
    for rel in texts:
        names.setdefault(fold(PurePosixPath(rel).stem), rel)
    for rel, text in texts.items():
        title = split_page(text)[0].get("title")
        if title:
            names.setdefault(fold(str(title).strip()), rel)
    return names


@dataclass
class ClaimsReport:
    claims: list[Claim]  # every claim in the wiki
    findings: list[Finding]  # limited to ``page`` when one was asked for
    page: str | None = None  # the page asked for, as a vault-relative path

    def on_page(self) -> list[Claim]:
        """The claims on the page asked for (all of them when none was)."""
        if self.page is None:
            return self.claims
        return [c for c in self.claims if c.page == self.page]


def find_page(texts: dict[str, str], page: str) -> str | None:
    """The vault-relative path ``page`` names: a path, [[link]], file name or title."""
    if page in texts:
        return page
    names = _resolver(texts)
    ref = page.strip().removeprefix("[[").removesuffix("]]").split("|", 1)[0]
    ref = ref.split("#", 1)[0].strip()
    return names.get(fold(PurePosixPath(ref).name.removesuffix(".md"))) or names.get(
        fold(ref)
    )


def check_claims(
    texts: dict[str, str],
    raw_stems: set[str],
    today: date,
    page: str | None = None,
) -> ClaimsReport:
    """Claims in ``texts`` (path -> text) and what looks wrong with them.

    ``page`` limits the findings to one page (a path, [[link]], file name or
    title; ``KeyError`` when there is none); the other pages are still read
    to resolve sources and to compare.
    """
    names = _resolver(texts)
    claims: list[Claim] = []
    for rel, text in texts.items():
        claims.extend(parse_claims(text, rel))
    wanted = None
    if page:
        wanted = find_page(texts, page)
        if wanted is None:
            raise KeyError(page)
    # raw files by name and by stem: [[invoice.pdf]] and [[invoice]] both count
    raw = {fold(s) for s in raw_stems} | {
        fold(PurePosixPath(s).stem) for s in raw_stems
    }

    def evidence(link: str) -> str | None:
        """The evidence a link names: a source or meeting page path, or ``raw``."""
        name = fold(PurePosixPath(link.strip()).name)
        key = name.removesuffix(".md")
        rel = names.get(key)
        if rel is not None:
            return rel if rel.startswith(_EVIDENCE) else None
        return "raw" if key in raw or name in raw else None

    # Evidence pages, newest first, with the pages each links to and its words.
    dated: list[tuple[date, str, set[str], set[str]]] = []
    for rel, text in texts.items():
        if not rel.startswith(_EVIDENCE):
            continue
        when = evidence_date(split_page(text)[0])
        if when is None:
            continue
        targets = {names[fold(t)] for t in wikilinks(text) if fold(t) in names}
        dated.append((when, rel, targets, _words(text)))
    dated.sort(key=lambda d: (d[0], d[1]), reverse=True)

    ids: dict[str, list[Claim]] = {}
    for c in claims:
        ids.setdefault(c.id, []).append(c)

    findings: list[Finding] = []

    def add(kind: str, c: Claim, note: str, other: Claim | None = None) -> None:
        if wanted is None or c.page == wanted or (other and other.page == wanted):
            findings.append(Finding(kind, c, note, other))

    for cid, same in sorted(ids.items()):
        if len(same) > 1:
            where = ", ".join(f"{x.stem}:{x.line_no}" for x in same)
            add("duplicate-id", same[0], f"c-{cid} is on {where}")
    for c in claims:
        if c.superseded_by and c.superseded_by not in ids:
            add("broken-supersede", c, f"c-{c.superseded_by} does not exist")
        if not c.current:
            continue
        if not any(evidence(s) for s in c.sources):
            add("no-source", c, "links no source page, meeting or raw file")
        if c.as_of is None:
            add("no-date", c, "has no 📅 as-of date")
            continue
        age = (today - c.as_of).days
        if age > STALE_DAYS:
            add("old", c, f"as of {c.as_of.isoformat()}, {age} days ago")
        words = _words(c.text)
        own = {e for s in c.sources if (e := evidence(s))}
        for when, rel, targets, said in dated:
            if when <= c.as_of:
                break
            if rel in own or c.page not in targets:
                continue
            if len(words & said) >= NEWER_SHARED_WORDS:
                stem = PurePosixPath(rel).stem
                add(
                    "newer-source", c, f"[[{stem}]] ({when.isoformat()}) is newer", None
                )
                break
    # Same subject: the page a claim is on, or a page the claim links that is
    # not its source.
    subjects: dict[str, list[Claim]] = {}
    for c in claims:
        if not c.current:
            continue
        keys = {c.page}
        for s in c.sources:
            rel = names.get(fold(s))
            if rel and not rel.startswith(_EVIDENCE):
                keys.add(rel)
        for k in keys:
            subjects.setdefault(k, []).append(c)
    seen: set[tuple[str, str]] = set()
    for group in subjects.values():
        for i, a in enumerate(group):
            for b in group[i + 1 :]:
                pair = (min(a.id, b.id), max(a.id, b.id))
                if pair in seen or a.id == b.id or not _similar(a, b):
                    continue
                seen.add(pair)
                if wanted is not None and a.page != wanted:
                    a, b = b, a  # name the fact on the page asked about first
                add("conflict", a, f"c-{b.id} on [[{b.stem}]] says {b.text!r}", b)
    findings.sort(
        key=lambda f: (list(KINDS).index(f.kind), f.claim.page, f.claim.line_no)
    )
    return ClaimsReport(claims, findings, wanted)


def claims_report(
    vault: Vault, today: date | None = None, page: str | None = None
) -> ClaimsReport:
    raw_dir = vault.root / "raw"
    raw = (
        {p.name for p in raw_dir.rglob("*") if p.is_file()}
        if raw_dir.is_dir()
        else set()
    )
    return check_claims(_pages(vault), raw, today or date.today(), page)


def claims_as_of(claims: list[Claim], day: date) -> list[Claim]:
    """The claims the wiki held on ``day``.

    A claim counts from its as-of date until the claim that supersedes it
    became true. A struck claim with no successor counts until it is known to
    be replaced, which is never in the past: it is left out. Undated claims
    are left out.
    """
    by_id = {c.id: c for c in claims}
    out: list[Claim] = []
    for c in claims:
        if c.as_of is None or c.as_of > day:
            continue
        if c.superseded:
            nxt = by_id.get(c.superseded_by or "")
            if nxt is None or nxt.as_of is None or nxt.as_of <= day:
                continue
        out.append(c)
    return sorted(out, key=lambda c: (c.page, c.as_of or date.min, c.line_no))


def render_findings(findings: list[Finding], limit: int = 50) -> str:
    if not findings:
        return "No problems found in the facts."
    lines: list[str] = []
    for kind, title in KINDS.items():
        these = [f for f in findings if f.kind == kind]
        if not these:
            continue
        lines.append(f"## {title} ({len(these)})")
        for f in these[:limit]:
            lines.append(
                f"- [[{f.claim.stem}]] c-{f.claim.id}: {f.claim.text} ({f.note})"
            )
        if len(these) > limit:
            lines.append(f"- ... and {len(these) - limit} more")
    return "\n".join(lines)


def render_claims(claims: list[Claim]) -> str:
    if not claims:
        return "No facts."
    lines: list[str] = []
    page = None
    for c in claims:
        if c.page != page:
            page = c.page
            lines.append(f"## [[{c.stem}]]")
        when = c.as_of.isoformat() if c.as_of else "no date"
        src = ", ".join(f"[[{s}]]" for s in c.sources) or "no source"
        mark = " (superseded)" if c.superseded else ""
        lines.append(f"- c-{c.id} {c.text} ({when}; {src}){mark}")
    return "\n".join(lines)
