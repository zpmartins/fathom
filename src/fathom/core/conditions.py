"""Safe `when:` condition language for approval-policy rules (F-013).

A hand-written tokenizer and recursive-descent parser. Nothing is ever passed
to eval/exec/getattr: identifiers are dotted paths looked up in plain dicts.

Grammar::

    or_expr    := and_expr ('or' and_expr)*
    and_expr   := not_expr ('and' not_expr)*
    not_expr   := 'not' not_expr | comparison
    comparison := operand (op operand)? | '(' or_expr ')'
    op         := '==' | '!=' | '<' | '>' | 'in' | 'not in'
                | 'starts_with' | 'not starts_with'
                | 'ends_with' | 'not ends_with'
    operand    := string | number | 'true' | 'false' | list | identifier
    list       := '[' (operand (',' operand)*)? ']'

Three-valued (Kleene) logic: every comparison is True, False or UNKNOWN
(None). UNKNOWN arises when an operand is unresolved (None) and for type
mismatches in < > starts_with ends_with (and their negations). `not UNKNOWN`
is UNKNOWN; `and` is False if any False, else UNKNOWN if any UNKNOWN; `or` is
True if any True, else UNKNOWN if any UNKNOWN. A standalone identifier is
UNKNOWN if unresolved, else its truthiness. `Condition.evaluate` is True only
when the result is definitely True, so absent arguments never fail open.

Bare words: a dotted path resolves against ctx. On the LEFT of a comparison
(and as a standalone operand) an undotted name resolves to ctx["args"][name],
then ctx[name], else None. On the RIGHT of a comparison (including inside a
list there) an undotted bare word is ALWAYS the string literal of the word and
is never looked up, so `method == GET` and `target in [Search, Next]` cannot be
redirected by an argument named `GET` or `Search`. Arguments are reachable on
the right only as `args.<name>`; ctx values only as dotted paths
(`system.safe_actions`).

Reserved names `agent`, `tool`, `source`, `system` (bare on the left, or
first segment of a dotted path) always resolve from ctx, never from args; use
`args.<name>` for an argument of that name. A bare reserved word on the right
is a literal like any other bare word.

Limits: sources over _MAX_SRC (10,000) characters and parenthesis/`not`
nesting deeper than _MAX_DEPTH (50) are rejected with ConditionError.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

_MAX_SRC = 10_000
_MAX_DEPTH = 50

_KEYWORDS = {"and", "or", "not", "in", "starts_with", "ends_with"}
_TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<num>-?\d+(?:\.\d+)?(?![\w.]))
  | (?P<ident>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)
  | (?P<str>'[^']*'|"[^"]*")
  | (?P<op>==|!=|<|>|\(|\)|\[|\]|,)
    """,
    re.VERBOSE,
)


class ConditionError(ValueError):
    """Raised for syntactically invalid or disallowed condition expressions."""


@dataclass(frozen=True)
class _Tok:
    kind: str  # num | ident | str | op | kw | end
    value: Any


def _tokenize(src: str) -> list[_Tok]:
    toks: list[_Tok] = []
    pos = 0
    while pos < len(src):
        m = _TOKEN_RE.match(src, pos)
        if not m:
            raise ConditionError(f"unexpected character {src[pos]!r} at position {pos}")
        pos = m.end()
        kind = m.lastgroup
        text = m.group()
        if kind == "ws":
            continue
        if kind == "num":
            toks.append(_Tok("num", float(text) if "." in text else int(text)))
        elif kind == "str":
            toks.append(_Tok("str", text[1:-1]))
        elif kind == "ident":
            if text in _KEYWORDS:
                toks.append(_Tok("kw", text))
            else:
                for seg in text.split("."):
                    if seg.startswith("_"):
                        raise ConditionError(
                            f"identifier segment {seg!r} may not start with '_'"
                        )
                toks.append(_Tok("ident", text))
        else:
            toks.append(_Tok("op", text))
    toks.append(_Tok("end", None))
    return toks


_Eval = Callable[[dict], bool | None]  # True / False / None (UNKNOWN)
_Val = Callable[[dict], Any]
_MISSING = object()


def _lookup(ctx: dict, parts: list[str]) -> Any:
    cur: Any = ctx
    for p in parts:
        if isinstance(cur, dict) and p in cur:
            cur = cur[p]
        else:
            return _MISSING
    return cur


# Reserved identity names: as a bare first segment they always resolve from
# ctx (never from args, which the agent controls). Args stay reachable via
# `args.<name>`.
RESERVED_NAMES = frozenset({"agent", "tool", "source", "system"})


def _resolve(name: str, ctx: dict, rhs: bool = False) -> Any:
    parts = name.split(".")
    if len(parts) == 1 and rhs:
        return name  # RHS bare word: always a literal, never a lookup
    if parts[0] in RESERVED_NAMES:
        val = _lookup(ctx, parts)
        return None if val is _MISSING else val
    if len(parts) == 1:
        args = ctx.get("args")
        if isinstance(args, dict) and name in args:
            return args[name]
        return ctx.get(name)
    val = _lookup(ctx, parts)
    return None if val is _MISSING else val


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _eq(a: Any, b: Any) -> bool:
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return a == b


def _tri_in(a: Any, b: Any) -> bool | None:
    if isinstance(b, (list, tuple)):
        if any(x is not None and _eq(a, x) for x in b):
            return True
        return None if any(x is None for x in b) else False
    if isinstance(a, str) and isinstance(b, str):
        return a in b
    return None


def _tri_starts(a: Any, b: Any) -> bool | None:
    return a.startswith(b) if isinstance(a, str) and isinstance(b, str) else None


def _tri_ends(a: Any, b: Any) -> bool | None:
    return a.endswith(b) if isinstance(a, str) and isinstance(b, str) else None


def _order(a: Any, b: Any, lt: bool) -> bool | None:
    if (_is_num(a) and _is_num(b)) or (isinstance(a, str) and isinstance(b, str)):
        return a < b if lt else a > b
    return None


def _apply(op: str, a: Any, b: Any) -> bool | None:
    """Return True/False, or None for UNKNOWN."""
    if a is None or b is None:
        return None
    if op == "==":
        return _eq(a, b)
    if op == "!=":
        return not _eq(a, b)
    negate = op.startswith("not ")
    base = op[4:] if negate else op
    if base == "in":
        r = _tri_in(a, b)
    elif base == "starts_with":
        r = _tri_starts(a, b)
    elif base == "ends_with":
        r = _tri_ends(a, b)
    elif base == "<":
        r = _order(a, b, True)
    else:
        r = _order(a, b, False)
    if r is None:
        return None
    return (not r) if negate else r


def _not(v: bool | None) -> bool | None:
    return None if v is None else not v


def _and(vals: Any) -> bool | None:
    unknown = False
    for v in vals:  # generator: short-circuits on first False
        if v is False:
            return False
        if v is None:
            unknown = True
    return None if unknown else True


def _or(vals: Any) -> bool | None:
    unknown = False
    for v in vals:
        if v is True:
            return True
        if v is None:
            unknown = True
    return None if unknown else False


class _Parser:
    def __init__(self, toks: list[_Tok]) -> None:
        self.toks = toks
        self.i = 0
        self.depth = 0

    def peek(self, off: int = 0) -> _Tok:
        return self.toks[min(self.i + off, len(self.toks) - 1)]

    def next(self) -> _Tok:
        t = self.peek()
        self.i += 1
        return t

    def is_op(self, v: str, off: int = 0) -> bool:
        t = self.peek(off)
        return t.kind == "op" and t.value == v

    def is_kw(self, v: str, off: int = 0) -> bool:
        t = self.peek(off)
        return t.kind == "kw" and t.value == v

    def expect_op(self, v: str) -> None:
        if not self.is_op(v):
            raise ConditionError(f"expected {v!r}")
        self.i += 1

    def enter(self) -> None:
        self.depth += 1
        if self.depth > _MAX_DEPTH:
            raise ConditionError("expression nested too deeply")

    def parse(self) -> _Eval:
        node = self.or_expr()
        if self.peek().kind != "end":
            raise ConditionError(f"unexpected trailing token {self.peek().value!r}")
        return node

    def or_expr(self) -> _Eval:
        self.enter()
        parts = [self.and_expr()]
        while self.is_kw("or"):
            self.i += 1
            parts.append(self.and_expr())
        self.depth -= 1
        if len(parts) == 1:
            return parts[0]
        return lambda ctx: _or(p(ctx) for p in parts)

    def and_expr(self) -> _Eval:
        parts = [self.not_expr()]
        while self.is_kw("and"):
            self.i += 1
            parts.append(self.not_expr())
        if len(parts) == 1:
            return parts[0]
        return lambda ctx: _and(p(ctx) for p in parts)

    def not_expr(self) -> _Eval:
        if self.is_kw("not") and not self._is_neg_op(1):
            self.i += 1
            self.enter()
            inner = self.not_expr()
            self.depth -= 1
            return lambda ctx: _not(inner(ctx))
        return self.comparison()

    def _is_neg_op(self, off: int) -> bool:
        return any(self.is_kw(k, off) for k in ("in", "starts_with", "ends_with"))

    def comparison(self) -> _Eval:
        if self.is_op("("):
            self.i += 1
            inner = self.or_expr()
            self.expect_op(")")
            return inner
        left_tok = self.peek()
        left = self.operand(False)
        op = self._operator()
        if op is None:

            def standalone(ctx: dict) -> bool | None:
                v = left(ctx)
                return None if v is None else bool(v)

            return standalone
        right_tok = self.peek()
        if (
            left_tok.kind in ("str", "num")
            and right_tok.kind == "ident"
            and "." not in right_tok.value
            and right_tok.value not in ("true", "false")
        ):
            raise ConditionError(
                f"literal on the left of '{op}': write it as "
                f"{right_tok.value} {op} {self._literal_text(left_tok)} "
                "(bare words on the right are literal text)"
            )
        right = self.operand(True)
        return lambda ctx: _apply(op, left(ctx), right(ctx))

    @staticmethod
    def _literal_text(tok: _Tok) -> str:
        return f"'{tok.value}'" if tok.kind == "str" else str(tok.value)

    def _operator(self) -> str | None:
        t = self.peek()
        if t.kind == "op" and t.value in ("==", "!=", "<", ">"):
            self.i += 1
            return t.value
        if t.kind == "kw":
            if t.value in ("in", "starts_with", "ends_with"):
                self.i += 1
                return t.value
            if t.value == "not" and self._is_neg_op(1):
                self.i += 2
                return f"not {self.toks[self.i - 1].value}"
        return None

    def operand(self, rhs: bool) -> _Val:
        t = self.next()
        if t.kind in ("str", "num"):
            v = t.value
            return lambda ctx: v
        if t.kind == "ident":
            name: str = t.value
            if name == "true":
                return lambda ctx: True
            if name == "false":
                return lambda ctx: False
            if self.is_op("("):
                raise ConditionError("function calls are not allowed")
            return lambda ctx: _resolve(name, ctx, rhs)
        if t.kind == "op" and t.value == "[":
            items: list[_Val] = []
            if not self.is_op("]"):
                items.append(self.operand(rhs))
                while self.is_op(","):
                    self.i += 1
                    items.append(self.operand(rhs))
            self.expect_op("]")
            return lambda ctx: [it(ctx) for it in items]
        if t.kind == "end":
            raise ConditionError("unexpected end of expression")
        raise ConditionError(f"unexpected token {t.value!r}")


@dataclass(frozen=True)
class Condition:
    source: str
    _fn: _Eval

    def evaluate3(self, ctx: dict) -> bool | None:
        """Raw tri-state result: True, False, or None (UNKNOWN)."""
        return self._fn(ctx)

    def evaluate(self, ctx: dict) -> bool:
        return self.evaluate3(ctx) is True


def compile_condition(src: str) -> Condition:
    if not isinstance(src, str) or not src.strip():
        raise ConditionError("empty condition")
    if len(src) > _MAX_SRC:
        raise ConditionError("condition too long")
    try:
        return Condition(src, _Parser(_tokenize(src)).parse())
    except RecursionError as e:  # pragma: no cover - guarded by _MAX_DEPTH
        raise ConditionError("expression nested too deeply") from e
