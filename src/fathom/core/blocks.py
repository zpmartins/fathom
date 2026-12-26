"""Generated blocks: ``<!-- name:start -->`` ... ``<!-- name:end -->``."""

from __future__ import annotations

import re


def _heading_end(text: str, heading: str) -> int | None:
    """Offset just after the first ``heading`` line outside fenced code."""
    pos = 0
    fenced = False
    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        end = pos + len(bare)
        pos += len(line)
        if bare.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and bare == heading:
            return end + (len(line) - len(bare))
    return None


def replace_block(
    text: str, name: str, content: str, *, heading: str | None = None
) -> str:
    """Replace the content of a generated block; text outside it is untouched.

    When the block is missing it is appended (after ``heading`` if given).
    Raises ValueError on duplicate start/end markers or an end before the start.
    """
    start = f"<!-- {name}:start -->"
    end = f"<!-- {name}:end -->"
    if text.count(start) > 1 or text.count(end) > 1:
        raise ValueError(f"block {name!r} has duplicate markers")
    s = text.find(start)
    e = text.find(end)
    if s == -1 and e == -1:
        at = _heading_end(text, heading) if heading else None
        if at == len(text) and not text.endswith("\n"):  # heading is the last line
            return f"{text}\n\n{start}\n{content}\n{end}\n"
        if at is not None:
            return f"{text[:at]}\n{start}\n{content}\n{end}\n{text[at:]}"
        head = f"{heading}\n\n" if heading else ""
        return f"{text}\n{head}{start}\n{content}\n{end}\n"
    if s == -1 or e == -1:
        raise ValueError(f"block {name!r} has an unmatched marker")
    if e < s:
        raise ValueError(f"block {name!r} ends before it starts")
    return f"{text[: s + len(start)]}\n{content}\n{text[e:]}"


def block_error(text: str, name: str) -> str | None:
    """Why ``replace_block`` would refuse ``text`` for block ``name`` (else None)."""
    try:
        replace_block(text, name, "")
    except ValueError as e:
        return str(e)
    return None


_BLOCK_RE = re.compile(
    r"<!-- (?P<name>[A-Za-z0-9_-]+):start -->.*?<!-- (?P=name):end -->", re.DOTALL
)


def has_block(text: str, name: str) -> bool:
    """True when ``text`` holds a start marker for block ``name``."""
    return f"<!-- {name}:start -->" in text


def strip_blocks(text: str) -> str:
    """``text`` without any generated block (markers and content)."""
    return _BLOCK_RE.sub("", text)
