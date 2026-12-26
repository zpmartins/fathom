"""Approval policy engine (F-013): allow / ask / deny for every tool call.

Fails closed: locked rules first, UNKNOWN conditions match ask/deny rules but
never allow rules, and anything unmatched falls to ``default`` (ask).
"""

from __future__ import annotations

import contextlib
import fcntl
import fnmatch
import os
import posixpath
import re
import tempfile
import threading
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any, Literal, get_args

import yaml

from fathom.core.conditions import Condition, ConditionError, compile_condition
from fathom.core.config import ConfigError, _line_for, ensure_home

Decision = Literal["allow", "ask", "deny"]
_DECISIONS = set(get_args(Decision))
_RANK = {"deny": 2, "ask": 1, "allow": 0}
_RULE_KEYS = {"tool", "source", "agent", "when", "decision"}


def decision_rank(decision: str) -> int:
    """Strictness of a decision: deny > ask > allow (KeyError if unknown)."""
    return _RANK[decision]


@dataclass
class Rule:
    tool: str | None = None
    source: str | None = None
    agent: str | None = None
    when: str | None = None
    decision: Decision = "ask"
    locked: bool = False
    _cond: Condition | None = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not (isinstance(self.decision, str) and self.decision in _DECISIONS):
            raise ValueError(f"invalid decision {self.decision!r}")
        if self.tool is None and self.source is None and self.agent is None:
            raise ValueError("rule needs at least one of tool/source/agent")
        if self.when is not None:
            self._cond = compile_condition(self.when)  # ConditionError propagates

    def specificity(self) -> tuple[bool, bool, bool, bool]:
        """(tool set, agent set, when set, source set); '*' counts as not set."""
        return (
            self.tool is not None and self.tool != "*",
            self.agent not in (None, "", "*"),
            self.when is not None,
            self.source is not None,
        )

    def __str__(self) -> str:
        parts = []
        for k in ("agent", "source", "tool"):
            v = getattr(self, k)
            if v is not None:
                parts.append(f"{k}={v}")
        if self.when is not None:
            parts.append(f"when='{self.when}'")
        return " ".join(parts)


@dataclass
class ToolCall:
    name: str
    source: str
    agent: str
    args: dict
    system: dict | None = None


@dataclass
class Verdict:
    decision: Decision
    rule: Rule | None
    reason: str


def _glob(pattern: str | None, value: str) -> bool:
    if pattern is None:
        return True
    return any(fnmatch.fnmatchcase(value, alt) for alt in pattern.split("|"))


SYSTEM_PAGES = "/vault/wiki/systems"


def normalize_vault_path(p: str) -> str:
    """Canonicalise a virtual path so `..`, `//`, `.`, `\\` and case tricks on
    the protected /vault/raw, /fathom and /vault/wiki/systems prefixes cannot
    slip past path rules."""
    p = p.replace("\\", "/")
    p = re.sub(r"/{2,}", "/", p)
    if not p.startswith("/"):
        p = "/" + p
    p = posixpath.normpath(p)
    if p.startswith("//"):  # normpath keeps exactly two leading slashes
        p = "/" + p.lstrip("/")
    for prefix in ("/vault/raw", "/fathom", SYSTEM_PAGES):
        n = len(prefix)
        if p[:n].lower() == prefix and (len(p) == n or p[n] == "/"):
            return prefix + p[n:]
    return p


_WRITE_TOOLS = "write_file|edit_file|delete"
LOCKED_RULES: list[Rule] = [
    Rule(
        tool=_WRITE_TOOLS,
        when="path == '/vault/raw' or path starts_with '/vault/raw/'",
        decision="deny",
        locked=True,
    ),
    Rule(
        tool=_WRITE_TOOLS,
        when="path == '/fathom' or path starts_with '/fathom/'",
        decision="deny",
        locked=True,
    ),
]
_LOCKED_REASONS = [
    "locked: writes to /vault/raw/ are not allowed",
    "locked: writes to /fathom/ are not allowed",
]


_WRITE_TOOL_NAMES = frozenset(_WRITE_TOOLS.split("|"))
SYSTEM_PAGES_REASON = (
    "locked: agents cannot change pages under /vault/wiki/systems/ (a system "
    "page is a setting: it decides where secrets are sent); the owner adds or "
    "changes systems in Settings → Systems or with fathom systems add"
)


def _folded(path: str) -> str:
    """``path`` compared the way a case-insensitive filesystem (macOS) does."""
    return unicodedata.normalize("NFKC", path).casefold()


MISSING_PATH_REASON = "a file change with no path cannot be checked: it asks"


def locked_floor(name: str, args: Any) -> tuple[Decision, str] | None:
    """The locked floor for agent changes to system pages, or None.

    A ``write_file``, ``edit_file`` or ``delete`` whose normalised path is
    ``/vault/wiki/systems`` or under it (matched case-insensitively), or a
    ``delete`` of a folder that holds it, is denied whatever the policy says:
    approvals.yaml, older homes and saved "always allow" rules included. A
    system page is a setting, and only the owner changes settings (Settings →
    Systems, ``fathom systems add``, an editor). A missing path fails closed:
    the call asks, so the owner sees it.
    """
    if name not in _WRITE_TOOL_NAMES:
        return None
    args = args if isinstance(args, dict) else {}
    raw = args["file_path"] if "file_path" in args else args.get("path")
    if not isinstance(raw, str):
        return "ask", MISSING_PATH_REASON
    path = _folded(normalize_vault_path(raw))
    if path == SYSTEM_PAGES or path.startswith(SYSTEM_PAGES + "/"):
        return "deny", SYSTEM_PAGES_REASON
    if name == "delete" and (SYSTEM_PAGES + "/").startswith(path.rstrip("/") + "/"):
        return "deny", SYSTEM_PAGES_REASON
    return None


def _context(call: ToolCall) -> dict:
    args = dict(call.args) if isinstance(call.args, dict) else {}
    if "file_path" in args:
        raw = args["file_path"]
    else:
        raw = args.get("path")
    if raw is not None:
        args["path"] = normalize_vault_path(raw) if isinstance(raw, str) else None
    return {
        "args": args,
        "system": call.system or {},
        "agent": call.agent,
        "tool": call.name,
        "source": call.source,
    }


def _matches(rule: Rule, call: ToolCall, ctx: dict) -> bool:
    if not (
        _glob(rule.tool, call.name)
        and _glob(rule.source, call.source)
        and _glob(rule.agent, call.agent)
    ):
        return False
    if rule._cond is None:
        return True
    r = rule._cond.evaluate3(ctx)
    if r is True:
        return True
    return r is None and rule.decision in ("ask", "deny")


class Policy:
    def __init__(self, default: Decision, rules: list[Rule]) -> None:
        if not (isinstance(default, str) and default in _DECISIONS):
            raise ValueError(f"invalid default {default!r}")
        self.default: Decision = default
        self.rules = list(rules)

    def add_rule(self, rule: Rule) -> None:
        if rule.locked:
            raise ValueError("locked rules cannot be added")
        self.rules.append(rule)

    def set_rule(self, rule: Rule) -> None:
        """Upsert: drop unlocked, condition-free rules with the same (tool, source, agent), then add."""
        if rule.locked:
            raise ValueError("locked rules cannot be added")
        key = (rule.tool, rule.source, rule.agent)
        self.rules = [
            r
            for r in self.rules
            if r.locked or r.when is not None or (r.tool, r.source, r.agent) != key
        ]
        self.rules.append(rule)

    def decide(self, call: ToolCall, *, include_locked: bool = True) -> Verdict:
        try:
            ctx = _context(call)
            locked = LOCKED_RULES if include_locked else []
            for rule, reason in zip(locked, _LOCKED_REASONS, strict=False):
                if _matches(rule, call, ctx):
                    return Verdict("deny", rule, reason)
            best: tuple | None = None
            for i, rule in enumerate(self.rules, 1):
                if _matches(rule, call, ctx):
                    key = (rule.specificity(), _RANK[rule.decision])
                    if best is None or key > best[0]:
                        best = (key, i, rule)
        except Exception as exc:  # noqa: BLE001 - fail closed on any evaluation problem
            return Verdict("deny", None, f"error evaluating policy: {exc}")
        if best is None:
            return Verdict(self.default, None, f"default → {self.default}")
        _, i, rule = best
        return Verdict(rule.decision, rule, f"rule #{i} ({rule}) → {rule.decision}")

    def shadow_check(self, call: ToolCall) -> Verdict:
        """Which unconditional owner rule decides ``call`` (for "still takes
        precedence" notes after saving a rule).

        Runs without real arguments, so locked rules and ``when`` rules are
        left out: with unknown arguments they would match only because of
        fail-closed evaluation, not because they really shadow the new rule.
        """
        plain = Policy(self.default, [r for r in self.rules if r.when is None])
        return plain.decide(call, include_locked=False)

    def save(self, path: Path | str) -> None:
        """Write the policy. Callers hold :func:`policy_file_lock`.

        An existing file is edited, not rewritten: rules that are still
        there keep their place, style and comments; rules no longer in the
        policy are removed and new ones are added at the end."""
        path = Path(path)
        rules = []
        for r in self.rules:
            if r.locked:
                continue
            d: dict[str, Any] = {
                k: getattr(r, k)
                for k in ("agent", "source", "tool", "when")
                if getattr(r, k) is not None
            }
            d["decision"] = r.decision
            rules.append(d)
        text = None
        if path.exists():
            try:
                text = _merged_text(
                    path.read_text(encoding="utf-8"), self.default, rules
                )
                _parse(text, path)  # what is written must load
            except Exception:  # noqa: BLE001 - an unreadable file is replaced whole
                text = None
        if text is None:
            text = yaml.safe_dump(
                {"default": self.default, "rules": rules},
                sort_keys=False,
                allow_unicode=True,
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise


_RULE_ORDER = ("agent", "source", "tool", "when", "decision")
_FILE_LOCKS: dict[Path, threading.Lock] = {}
_FILE_LOCKS_GUARD = threading.Lock()


@contextlib.contextmanager
def policy_file_lock(path: Path | str) -> Iterator[None]:
    """The lock every writer of one approvals file holds: a thread lock in
    this process and a ``flock`` on ``<file>.lock`` across processes (the
    server's "always" answers, ``fathom approvals`` in a terminal)."""
    key = Path(path).resolve()
    with _FILE_LOCKS_GUARD:
        lock = _FILE_LOCKS.setdefault(key, threading.Lock())
    with lock:
        fd = os.open(key.with_name(key.name + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def policy_yaml() -> Any:
    """The ruamel loader/dumper that keeps approvals.yaml's comments and style."""
    from ruamel.yaml import YAML

    y = YAML()
    y.preserve_quotes = True
    y.indent(mapping=2, sequence=4, offset=2)
    y.width = 4096
    return y


def _comment_lines(tokens: Any) -> list[str]:
    """The comment lines (``# ...``) held by a token or a list of tokens."""
    if tokens is None:
        return []
    out: list[str] = []
    for tok in tokens if isinstance(tokens, list) else [tokens]:
        if tok is None:
            continue
        out += [
            ln.strip() for ln in tok.value.splitlines() if ln.strip().startswith("#")
        ]
    return out


def _is_block_map(item: Any) -> bool:
    return isinstance(item, dict) and len(item) > 0 and not item.fa.flow_style()  # pyright: ignore[reportAttributeAccessIssue] (ruamel.yaml CommentedMap/Seq)


def _take_before(seq: Any, i: int, doc: Any = None) -> list[str]:
    """Remove and return the comment lines just above rule ``i``.

    ruamel keeps them in one of three places: the list's own comment (above
    the first rule), the list's item comments (between flow-style rules), or
    the last key of the previous rule (after a block-style rule)."""
    lines: list[str] = []
    if i == 0:
        # Kept twice: on the list, and on the "rules" key (which is printed).
        slot = doc.ca.items.get("rules") if doc is not None else None
        if slot and len(slot) > 3 and slot[3]:
            lines += _comment_lines(slot[3])
            slot[3] = None
        elif seq.ca.comment and len(seq.ca.comment) > 1:
            lines += _comment_lines(seq.ca.comment[1])
        if seq.ca.comment and len(seq.ca.comment) > 1:
            seq.ca.comment[1] = None
        return lines
    entry = seq.ca.items.get(i)
    if entry and len(entry) > 1 and entry[1]:
        lines += _comment_lines(entry[1])
        entry[1] = None
    prev = seq[i - 1]
    if isinstance(prev, dict) and prev:
        last = list(prev.keys())[-1]
        slot = prev.ca.items.get(last)  # pyright: ignore[reportAttributeAccessIssue] (ruamel.yaml CommentedMap/Seq)
        if slot and len(slot) > 2 and slot[2] is not None:
            lines = _comment_lines(slot[2]) + lines
            slot[2] = None
    return lines


def _token(lines: list[str]) -> Any:
    """One comment token holding ``lines``, indented as the rules are."""
    from ruamel.yaml.error import CommentMark
    from ruamel.yaml.tokens import CommentToken

    text = lines[0] + "\n" + "".join(f"  {ln}\n" for ln in lines[1:])
    return CommentToken(text, CommentMark(2), None)


def _put_before(seq: Any, i: int, lines: list[str], doc: Any = None) -> None:
    """Put comment lines just above rule ``i`` (or after the last rule)."""
    from ruamel.yaml.error import CommentMark
    from ruamel.yaml.tokens import CommentToken

    if not lines:
        return
    if i == 0 and len(seq) > 0:
        if not seq.ca.comment:
            seq.ca.comment = [None, None]
        token = _token([*lines, *_comment_lines(seq.ca.comment[1])])
        seq.ca.comment[1] = [token]  # pyright: ignore[reportArgumentType, reportCallIssue] (ruamel.yaml CommentedMap/Seq)
        if doc is not None:
            slot = doc.ca.items.setdefault("rules", [None, None, None, None])
            slot[3] = [token]
        return
    prev = seq[i - 1] if 0 < i <= len(seq) else None
    if isinstance(prev, dict) and prev and _is_block_map(prev):
        # after a block-style rule: on its last key
        last = list(prev.keys())[-1]
        slot = prev.ca.items.setdefault(last, [None, None, None, None])  # pyright: ignore[reportAttributeAccessIssue] (ruamel.yaml CommentedMap/Seq)
        body = "".join(f"  {ln}\n" for ln in [*_comment_lines(slot[2]), *lines])
        slot[2] = CommentToken(f"\n{body}", CommentMark(2), None)
    elif i < len(seq):
        entry = seq.ca.items.setdefault(i, [None, None, None, None])
        entry[1] = [_token([*lines, *_comment_lines(entry[1])])]
    else:
        # after the last flow-style rule: at the end of the list
        seq.ca.end = [_token([*lines, *_comment_lines(getattr(seq.ca, "end", None))])]


def delete_rule(seq: Any, i: int, doc: Any = None) -> None:
    """Delete rule ``i`` and keep every comment line around it: the lines
    above it and those after it go above the rule that takes its place."""
    above = _take_before(seq, i, doc)
    below = _take_before(seq, i + 1, doc) if i + 1 < len(seq) else []
    if i == len(seq) - 1 and isinstance(seq[i], dict) and seq[i]:
        # comment lines after the last rule live on its last key
        last = list(seq[i].keys())[-1]
        slot = seq[i].ca.items.get(last)
        if slot and len(slot) > 2 and slot[2] is not None:
            below += _comment_lines(slot[2])
            slot[2] = None
    del seq[i]
    _put_before(seq, i, above + below, doc)


def _merged_text(text: str, default: str, rules: list[dict[str, Any]]) -> str:
    """``text`` with its default and rules set to these, edited in place."""
    import io

    from ruamel.yaml.comments import CommentedMap, CommentedSeq

    y = policy_yaml()
    doc = y.load(text)
    if not isinstance(doc, CommentedMap):
        raise TypeError("not a mapping")
    seq = doc.get("rules")
    if not isinstance(seq, CommentedSeq):
        seq = CommentedSeq()
        doc["rules"] = seq
    wanted = list(rules)
    # Keep each existing rule that is still wanted (first match), drop the rest.
    for idx in range(len(seq) - 1, -1, -1):
        item = seq[idx]
        plain = (
            {k: item[k] for k in _RULE_ORDER if item.get(k) is not None}
            if isinstance(item, dict)
            else None
        )
        if plain is not None and plain.get("decision") is None:
            plain["decision"] = "ask"
        if plain is not None and plain in wanted:
            wanted.remove(plain)
        else:
            delete_rule(seq, idx, doc)  # its comment lines stay
    for rule in wanted:
        m = CommentedMap((k, rule[k]) for k in _RULE_ORDER if k in rule)
        m.fa.set_flow_style()
        seq.append(m)
    doc["default"] = default
    buf = io.StringIO()
    y.dump(doc, buf)
    return buf.getvalue()


def _parse(text: str, path: Path) -> Policy:
    try:
        return _parse_inner(text, path)
    except ConfigError:
        raise
    except Exception as exc:
        raise ConfigError(path, None, f"invalid policy: {exc}") from exc


def _parse_inner(text: str, path: Path) -> Policy:
    try:
        root = yaml.compose(text)
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        raise ConfigError(
            path, mark.line + 1 if mark else None, f"invalid YAML: {exc}"
        ) from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(path, 1, "top level must be a mapping")

    def err(loc: tuple, msg: str) -> ConfigError:
        return ConfigError(path, _line_for(root, loc), msg)

    for k in data:
        if k not in ("default", "rules"):
            raise err((k,), f"unknown key {k!r} (expected 'default' and 'rules')")
    default = data.get("default", "ask")
    if not (isinstance(default, str) and default in _DECISIONS):
        raise err(
            ("default",), f"default must be one of allow/ask/deny, got {default!r}"
        )
    raw_rules = data.get("rules") or []
    if not isinstance(raw_rules, list):
        raise err(("rules",), "rules must be a list")
    rules: list[Rule] = []
    for i, item in enumerate(raw_rules):
        loc = ("rules", i)
        if not isinstance(item, dict):
            raise err(loc, "rule must be a mapping")
        for k in item:
            if k == "locked":
                raise err((*loc, k), "'locked' cannot be set in the policy file")
            if k not in _RULE_KEYS:
                raise err((*loc, k), f"unknown rule key {k!r}")
        for k in ("tool", "source", "agent", "when"):
            if k in item and not isinstance(item[k], str):
                raise err((*loc, k), f"{k} must be a string")
        dec = item.get("decision")
        if not (isinstance(dec, str) and dec in _DECISIONS):
            raise err(
                (*loc, "decision"),
                f"decision must be one of allow/ask/deny, got {item.get('decision')!r}",
            )
        if not any(item.get(k) for k in ("tool", "source", "agent")):
            raise err(loc, "rule needs at least one of tool/source/agent")
        try:
            rules.append(Rule(**item))
        except ConditionError as exc:
            raise err((*loc, "when"), f"invalid when condition: {exc}") from exc
        except ValueError as exc:
            raise err(loc, str(exc)) from exc
    return Policy(default, rules)  # pyright: ignore[reportArgumentType] (checked against _DECISIONS above)


def load_policy(path: Path | str) -> Policy:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(path, None, f"cannot read policy: {exc}") from exc
    return _parse(text, path)


def _default_text() -> str:
    return (
        resources.files("fathom.resources.defaults")
        .joinpath("approvals.yaml")
        .read_text(encoding="utf-8")
    )


def load_default_policy() -> Policy:
    return _parse(_default_text(), Path("approvals.yaml"))


class PolicyStore:
    """Hot-reloading policy file; keeps the last valid policy on errors."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.last_error: ConfigError | None = None
        if not self.path.exists():
            ensure_home(self.path.parent)  # the policy file lives in the Fathom home
            self.path.write_text(_default_text(), encoding="utf-8")
        self._sig = self._signature()
        self._policy = load_policy(self.path)  # raises on first-load failure

    def _signature(self) -> tuple[int, ...] | None:
        try:
            st = self.path.stat()
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size, st.st_ino, st.st_ctime_ns)

    def current(self) -> Policy:
        sig = self._signature()
        if sig != self._sig:
            try:
                self._policy = load_policy(self.path)
                self.last_error = None
            except ConfigError as exc:
                self.last_error = exc
            self._sig = sig
        return self._policy
