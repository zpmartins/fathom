"""Naming styles: what the web UI calls things (F-050, ADR-0015, ADR-0019).

A style is one small YAML file of words. The built-in ones (``BUILTIN``)
are in ``resources/names/`` and the web app is built from the same
files; the owner's own are in ``<home>/names/<id>.yaml``. An own style starts
from a built-in one (``base``) and holds only the words it changes, so a word
added to Fathom later has a value in every style.

Styles change labels only: the vault, the API and the agents' prompts keep the
formal names. Files are data, never code. Which style a browser shows is kept
in that browser. The one place a word means something to Fathom is a line
typed into the worklog or quick capture ("the station Tidepool"), see ``cues``.
"""

from __future__ import annotations

import io
import os
import re
import threading
from dataclasses import dataclass, field
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from slugify import slugify

BUILTIN = (
    "plain",
    "formal",
    "nautical",
    "galaxy",
    "epic-quest",
    "pirates",
)
PICTURES = ("none", "fleet-map", "star-map", "quest-map", "treasure-map")
MAX_WORD = 40
MAX_HINT = 160
MAX_BYTES = 64_000
MAX_STYLES = 50
_LOCK = threading.RLock()
_ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
_META = ("title", "hint", "base", "picture")
_LONG = ("hint", "communities_hint")  # sentences, not labels
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]")

Words = dict[str, "str | dict[str, str]"]


class NamesError(ValueError):
    """A style that cannot be read or saved; the message is for the owner."""


class NoSuchStyle(NamesError):
    pass


@dataclass
class Style:
    id: str
    title: str
    hint: str = ""
    base: str = "plain"
    picture: str | None = None  # None: the base style's
    words: Words = field(default_factory=dict)  # only the words it changes
    ignored: list[str] = field(default_factory=list)  # keys Fathom doesn't know

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "hint": self.hint,
            "base": self.base,
            "picture": self.picture,
            "words": self.words,
            "ignored": self.ignored,
        }


def _load_yaml(text: str) -> Any:
    # YAML 1.2, as the web build reads it: "On" and "No" are words, not booleans
    try:
        return YAML(typ="safe", pure=True).load(text)
    except (YAMLError, ValueError, RecursionError) as e:
        mark = getattr(e, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark is not None else ""
        raise NamesError(f"not a valid YAML file{where}") from None


@cache
def _known() -> dict[str, frozenset[str] | None]:
    """Every word a style can set (the formal style's); for a group of status
    words, its keys."""
    text = (resources.files("fathom.resources") / "names" / "formal.yaml").read_text(
        encoding="utf-8"
    )
    return {
        k: frozenset(v) if isinstance(v, dict) else None
        for k, v in _load_yaml(text).items()
        if k not in _META
    }


def _word(value: Any, what: str, limit: int = MAX_WORD) -> str:
    """One label, or "" when left empty."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise NamesError(f"{what} must be text (put it in quotes)")
    value = value.strip()
    if _CONTROL_RE.search(value):
        raise NamesError(f"{what} must be on one line")
    if len(value) > limit:
        raise NamesError(f"{what} is too long (at most {limit} characters)")
    return value


def parse(data: Any, style_id: str) -> Style:
    """Check a style's content. Empty words fall back to the base style's;
    unknown keys (from a newer Fathom, or a typo) are left out and named."""
    if not isinstance(data, dict):
        raise NamesError("a style is a list of `name: word` lines")
    title = _word(data.get("title"), "title")
    if not title:
        raise NamesError("the style needs a title")
    base = _word(data.get("base"), "base") or "plain"
    if base not in BUILTIN:
        raise NamesError(f"base must be one of {', '.join(BUILTIN)}")
    picture = _word(data.get("picture"), "picture") or None
    if picture is not None and picture not in PICTURES:
        raise NamesError(f"picture must be one of {', '.join(PICTURES)}")
    style = Style(
        style_id, title, _word(data.get("hint"), "hint", MAX_HINT), base, picture
    )
    known = _known()
    for key, value in data.items():
        if key in _META:
            continue
        if key not in known:
            style.ignored.append(str(key)[:MAX_WORD])
            continue
        group = known[key]
        if group is None:
            word = _word(value, key, MAX_HINT if key in _LONG else MAX_WORD)
            if word:
                style.words[key] = word
            continue
        if value is None:
            continue
        if not isinstance(value, dict):
            raise NamesError(
                f"{key} must be a group of words: {', '.join(sorted(group))}"
            )
        words: dict[str, str] = {}
        for k, v in value.items():
            if k not in group:
                style.ignored.append(f"{key}.{k}"[:MAX_WORD])
            elif word := _word(v, f"{key}.{k}"):
                words[k] = word
        if words:
            style.words[key] = words
    return style


# -- the owner's files ---------------------------------------------------------------


def names_dir(home: Path) -> Path:
    return Path(home) / "names"


def _path(home: Path, style_id: str) -> Path:
    if not _ID_RE.match(style_id) or style_id in BUILTIN:
        raise NoSuchStyle("no naming style of yours has that name")
    return names_dir(home) / f"{style_id}.yaml"


def _read(path: Path) -> str:
    try:
        if path.stat().st_size > MAX_BYTES:
            raise NamesError("the file is too large for a naming style")
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise NamesError("the file is not text (UTF-8)") from None
    except OSError as e:
        raise NamesError(f"the file cannot be read ({e.strerror})") from None


def list_own(home: Path) -> tuple[list[Style], list[dict[str, str]]]:
    """The owner's styles, and the files that don't work with the reason."""
    folder = names_dir(home)
    found: list[Style] = []
    errors: list[dict[str, str]] = []
    if not folder.is_dir():
        return found, errors
    files = [p for p in folder.iterdir() if p.suffix.lower() in (".yaml", ".yml")]
    for path in sorted(files, key=lambda p: p.name):
        if path.name.startswith("."):
            continue
        try:
            if path.stem in BUILTIN:
                raise NamesError(
                    "this name belongs to a built-in style; rename the file"
                )
            if path.suffix != ".yaml" or not _ID_RE.match(path.stem):
                raise NamesError(
                    "rename the file: small letters, digits and dashes, ending in .yaml"
                )
            if len(found) >= MAX_STYLES:
                raise NamesError(f"only the first {MAX_STYLES} styles are used")
            found.append(parse(_load_yaml(_read(path)), path.stem))
        except NamesError as e:
            errors.append({"file": path.name, "error": str(e)})
    return found, errors


def _new_path(home: Path, title: str) -> Path:
    stem = slugify(title, max_length=36) or "style"
    if not _ID_RE.match(stem):
        stem = f"style-{stem}"[:36].rstrip("-")
    folder = names_dir(home)
    taken = {p.stem.lower() for p in folder.iterdir()} if folder.is_dir() else set()
    n, name = 1, stem
    while name in taken or name in BUILTIN:
        n += 1
        name = f"{stem}-{n}"
    return folder / f"{name}.yaml"


def _room(home: Path) -> None:
    if len(list_own(home)[0]) >= MAX_STYLES:
        raise NamesError(f"there are already {MAX_STYLES} styles; delete one first")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".yaml.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _ruamel() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.width = 4096
    return y


def _dump(y: YAML, data: Any) -> str:
    buf = io.StringIO()
    y.dump(data, buf)
    return buf.getvalue()


def _fill(doc: Any, style: Style) -> None:
    """Put ``style`` into a loaded file, touching only the keys Fathom knows."""

    def put(node: Any, key: str, value: Any) -> None:
        if value:
            node[key] = value
        else:
            node.pop(key, None)

    put(doc, "title", style.title)
    put(doc, "hint", style.hint)
    put(doc, "base", style.base)
    put(doc, "picture", style.picture)
    for key, group in _known().items():
        value = style.words.get(key)
        node = doc.get(key)
        if group is not None and isinstance(value, dict) and isinstance(node, dict):
            for k in sorted(group):
                put(node, k, value.get(k))
        else:
            put(doc, key, value)


def create(home: Path, data: Any) -> Style:
    """Save a new style under a file name made from its title."""
    with _LOCK:
        _room(home)
        style = parse(data, "new")
        path = _new_path(home, style.title)
        doc: dict[str, Any] = {}
        _fill(doc, style)
        _write(path, _dump(_ruamel(), doc))
        style.id = path.stem
        return style


def import_text(home: Path, text: str) -> Style:
    """Add a style someone shared, kept as they wrote it."""
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise NamesError("the file is too large for a naming style")
    with _LOCK:
        _room(home)
        style = parse(_load_yaml(text), "new")
        path = _new_path(home, style.title)
        _write(path, text)
        style.id = path.stem
        return style


def save(home: Path, style_id: str, data: Any) -> Style:
    """Change a style, keeping the file's comments and any keys of its own."""
    with _LOCK:
        path = _path(home, style_id)
        if not path.is_file():
            raise NoSuchStyle("no naming style of yours has that name")
        style = parse(data, style_id)
        text = _read(path)
        parse(_load_yaml(text), style_id)  # a broken file is not written over
        y = _ruamel()
        doc = y.load(text)
        _fill(doc, style)
        _write(path, _dump(y, doc))
        return style


def delete(home: Path, style_id: str) -> None:
    with _LOCK:
        path = _path(home, style_id)
        if not path.is_file():
            raise NoSuchStyle("no naming style of yours has that name")
        path.unlink()


def export_text(home: Path, style_id: str) -> str:
    path = _path(home, style_id)
    if not path.is_file():
        raise NoSuchStyle("no naming style of yours has that name")
    return _read(path)


# -- words that say what kind of page a name is --------------------------------------

_CUE_WORDS = {
    "initiative": ("initiative", "initiatives"),
    "platform": ("platform", "platforms"),
    "community": ("community", "communities"),
}


def cues(home: Path) -> list[tuple[str, str]]:
    """(word or words, page kind) for what the owner's styles call an
    initiative, a platform and a community, for the worklog and capture."""
    try:
        styles, _ = list_own(home)
    except OSError:
        return []
    return [
        (word, kind)
        for style in styles
        for kind, keys in _CUE_WORDS.items()
        for key in keys
        if isinstance(word := style.words.get(key), str)
    ]
