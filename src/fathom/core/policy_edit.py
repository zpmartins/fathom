"""Edit ``approvals.yaml`` from the web UI (Settings → Approvals).

An edit is guarded by a version (the file's hash), so it never overwrites a
rule saved in the meantime, such as an "always allow" answer. Rules are
changed in place, so the file's comments are kept. Every rule is checked as the policy engine
loads it; nothing is written unless the whole file loads.
"""

from __future__ import annotations

import hashlib
import io
import os
import tempfile
from pathlib import Path
from typing import Any

from fathom.core.policy import (
    _LOCKED_REASONS,
    LOCKED_RULES,
    SYSTEM_PAGES_REASON,
    PolicyStore,
    Rule,
    _parse,
    delete_rule,
    policy_file_lock,
    policy_yaml,
)
from fathom.core.settings_guard import SETTINGS_REASON

FILE = "approvals.yaml"
_KEYS = ("agent", "source", "tool", "when", "decision")


class PolicyConflict(Exception):
    """The file changed since the editor read it."""


def _path(home: Path) -> Path:
    path = Path(home) / FILE
    if not path.exists():
        PolicyStore(path)  # writes the shipped defaults
    return path


def version_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _rule_dict(r: Rule) -> dict[str, Any]:
    return {k: getattr(r, k) for k in _KEYS}


def read_policy(home: Path) -> dict[str, Any]:
    """The default, the owner's rules (numbered as the engine numbers them),
    the locked rules and the file's version."""
    path = _path(home)
    text = path.read_text(encoding="utf-8")
    error = None
    try:
        policy = _parse(text, path)
        default = policy.default
        rules = [{"id": i, **_rule_dict(r)} for i, r in enumerate(policy.rules, 1)]
    except Exception as exc:  # noqa: BLE001 - shown so the owner can fix the file
        error, default, rules = str(exc), "ask", []
    locked = [
        {"rule": str(r), "decision": r.decision, "reason": why}
        for r, why in zip(LOCKED_RULES, _LOCKED_REASONS, strict=True)
    ]
    locked.append(
        {
            "rule": "tool=write_file|edit_file|delete path under /vault/wiki/systems/",
            "decision": "deny",
            "reason": SYSTEM_PAGES_REASON,
        }
    )
    locked.append(
        {
            "rule": "any tool whose arguments name the Fathom home, an agents "
            "folder or Fathom's own web server",
            "decision": "deny",
            "reason": SETTINGS_REASON,
        }
    )
    locked.append(
        {
            "rule": "source=mcp:* tool with no setting (Settings → MCP servers)",
            "decision": "ask",
            "reason": "an MCP tool runs only by its own setting; approval rules "
            "can still block it but cannot let it run",
        }
    )
    return {
        "default": default,
        "rules": rules,
        "locked": locked,
        "version": version_of(text),
        "error": error,
    }


def _clean(rule: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k in _KEYS:
        v = rule.get(k)
        if isinstance(v, str):
            v = v.strip()
        if v not in (None, ""):
            out[k] = v
    out.setdefault("decision", "ask")
    Rule(**out)  # ValueError / ConditionError name the problem
    return out


def save_policy(
    home: Path, default: str, rules: list[dict[str, Any]], version: str
) -> dict[str, Any]:
    """Set the default and the owner's rules. Each rule that came from the
    file carries its number as ``id`` (as :func:`read_policy` numbered it);
    rules without one are new, and a numbered rule left out is removed.
    Comments stay where they are. Order does not matter to the engine (the
    most specific rule wins), so new rules go at the end.

    Raises PolicyConflict when the file changed since ``version``, and
    ValueError for an invalid rule."""
    from ruamel.yaml import YAMLError
    from ruamel.yaml.comments import CommentedMap, CommentedSeq

    if default not in ("allow", "ask", "deny"):
        raise ValueError(f"invalid default {default!r}")
    kept: dict[int, dict[str, Any]] = {}
    added: list[dict[str, Any]] = []
    for i, rule in enumerate(rules, 1):
        try:
            clean = _clean(rule)
        except Exception as exc:  # noqa: BLE001 - reported with the rule's number
            raise ValueError(f"rule {i}: {exc}") from None
        rid = rule.get("id")
        if rid is None:
            added.append(clean)
        elif not isinstance(rid, int) or rid in kept:
            raise ValueError(f"rule {i}: invalid id {rid!r}")
        else:
            kept[rid] = clean
    path = _path(home)
    with policy_file_lock(path):
        text = path.read_text(encoding="utf-8")
        if version_of(text) != version:
            raise PolicyConflict(
                "approvals.yaml changed since you opened it (perhaps an "
                "'always' answer); reload and make your change again"
            )
        try:
            _parse(text, path)
        except Exception as exc:  # noqa: BLE001 - its rules would be lost
            raise ValueError(
                f"approvals.yaml does not load ({exc}); fix the file by hand first"
            ) from None
        y = policy_yaml()
        try:
            doc = y.load(text)
        except YAMLError as exc:  # e.g. a duplicate key PyYAML accepts
            raise ValueError(
                f"approvals.yaml cannot be edited here ({exc.__class__.__name__}); "
                "fix the file by hand first"
            ) from None
        if not isinstance(doc, CommentedMap):
            doc = CommentedMap()
        seq = doc.get("rules")
        if not isinstance(seq, CommentedSeq):
            seq = CommentedSeq()
            doc["rules"] = seq
        if any(not 1 <= rid <= len(seq) for rid in kept):
            raise ValueError("a rule id does not match the file; reload")
        # Remove from the end so the numbers of the others hold.
        for idx in range(len(seq), 0, -1):
            if idx not in kept:
                delete_rule(seq, idx - 1, doc)  # its comment lines stay
        for item, rid in zip(seq, sorted(kept), strict=True):
            want = kept[rid]
            for k in _KEYS:
                if k in want:
                    if item.get(k) != want[k]:
                        item[k] = want[k]
                elif k in item:
                    del item[k]
        for rule in added:
            m = CommentedMap((k, rule[k]) for k in _KEYS if k in rule)
            m.fa.set_flow_style()
            seq.append(m)
        doc["default"] = default
        buf = io.StringIO()
        y.dump(doc, buf)
        new_text = buf.getvalue()
        _parse(new_text, path)  # the engine must load what is written
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{FILE}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(new_text)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
    return read_policy(home)


def add_rules(home: Path, rules: list[dict[str, Any]]) -> None:
    """Upsert rules the way ``fathom approvals set`` does (same tool, source
    and agent replace an unconditional rule)."""
    from fathom.core.policy import load_policy

    path = _path(home)
    with policy_file_lock(path):
        policy = load_policy(path)
        for r in rules:
            policy.set_rule(Rule(**r))
        policy.save(path)
