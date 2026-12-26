"""The vault's history for the owner: what a commit changed, and undoing it.

``commit_details`` lists a commit's files with their diffs. ``undo_commit``
makes a new commit that reverses one (``git revert``), keeping ``raw/`` as it
is: sources are the record of what came in, so undoing an agent's turn undoes
its wiki changes and keeps the email or document it saved. Wholly generated
files (``wiki/actions.md``, ``graph/``) are not reversed but regenerated, with
the derived blocks, in the same commit. The reverse patch is checked against
the vault first: when later changes touch the same lines, nothing changes at
all. History is never rewritten.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from typing import Any

from fathom.core.vault import Vault

SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")
MAX_FILES = 200
KEPT_ROOTS = ("raw/",)  # never changed by an undo
GENERATED = ("wiki/actions.md", "graph/")  # rebuilt, not reversed


class HistoryError(ValueError):
    """A commit that cannot be shown or undone; the message says why."""


@dataclass
class FileChange:
    path: str
    status: str  # A, M, D, R
    added: int | None  # None for a binary file
    removed: int | None
    patch: str = ""


@dataclass
class CommitDetails:
    sha: str
    subject: str
    author: str
    at: str
    parents: list[str]
    files: list[FileChange] = field(default_factory=list)
    more_files: int = 0
    undo_note: str | None = None  # why it cannot be undone (None: it can)

    def as_json(self) -> dict[str, Any]:
        return {
            "sha": self.sha,
            "subject": self.subject,
            "author": self.author,
            "at": self.at,
            "parents": self.parents,
            "files": [f.__dict__ for f in self.files],
            "more_files": self.more_files,
            "can_undo": self.undo_note is None,
            "undo_note": self.undo_note,
        }


def _git(
    vault: Vault, *args: str, check: bool = True, input: str | None = None
) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "core.quotePath=false", *args],
        input=input,
        cwd=vault.root,
        capture_output=True,
        text=True,
        errors="replace",
        check=check,
    )


def resolve_commit(vault: Vault, sha: str) -> str:
    """The full sha of ``sha``, a commit of the vault's history."""
    if not SHA_RE.match(sha or ""):
        raise HistoryError(f"not a commit id: {sha!r}")
    res = _git(vault, "rev-parse", "--verify", "-q", f"{sha}^{{commit}}", check=False)
    full = res.stdout.strip()
    if res.returncode != 0 or not full:
        raise HistoryError(f"no commit {sha} in the vault")
    on_branch = _git(vault, "merge-base", "--is-ancestor", full, "HEAD", check=False)
    if on_branch.returncode != 0:
        raise HistoryError(f"commit {sha} is not in the vault's history")
    return full


def _changes(vault: Vault, sha: str, parents: list[str]) -> list[tuple[str, str]]:
    """Every (status, path) the commit changed, NUL-separated (any file name)."""
    base = parents[0] if parents else "--root"
    args = ["diff-tree", "-r", "-z", "--no-renames", "--name-status"]
    out = _git(vault, *args, base, sha).stdout
    parts = out.split("\0")
    if not parents and parts and SHA_RE.match(parts[0] or ""):
        parts = parts[1:]  # --root prints the commit id first
    pairs: list[tuple[str, str]] = []
    for i in range(0, len(parts) - 1, 2):
        if parts[i]:
            pairs.append((parts[i][:1], parts[i + 1]))
    return pairs


def _numstat(
    vault: Vault, sha: str, base: list[str]
) -> dict[str, tuple[int | None, int | None]]:
    out = _git(
        vault, "show", "--format=", "--numstat", "-z", "--no-renames", *base, sha
    ).stdout
    counts: dict[str, tuple[int | None, int | None]] = {}
    for row in out.split("\0"):
        parts = row.strip("\n").split("\t", 2)
        if len(parts) == 3:
            a, r, path = parts
            counts[path] = (
                int(a) if a.isdigit() else None,
                int(r) if r.isdigit() else None,
            )
    return counts


def _patch(vault: Vault, sha: str, parents: list[str], path: str) -> str:
    args = (
        ["diff", "--no-color", "--no-renames", parents[0], sha]
        if parents
        else ["show", "--format=", "--no-color", "--root", sha]
    )
    return _git(vault, *args, "--", f":(literal){path}").stdout


def _undo_note(parents: list[str], targets: list[str]) -> str | None:
    if len(parents) != 1:
        return (
            "the vault's first commit cannot be undone"
            if not parents
            else "a merge cannot be undone here"
        )
    if not targets:
        return "it only changed sources in raw/ or generated files"
    return None


def _targets(changes: list[tuple[str, str]]) -> list[str]:
    """The paths an undo reverses: not sources, not wholly generated files."""
    return [
        p
        for _, p in changes
        if not p.startswith(KEPT_ROOTS) and not p.startswith(GENERATED)
    ]


def commit_details(vault: Vault, sha: str) -> CommitDetails:
    full = resolve_commit(vault, sha)
    meta = _git(vault, "show", "-s", "--format=%H%x1f%P%x1f%an%x1f%aI%x1f%s", full)
    h, parents, author, at, subject = (
        meta.stdout.rstrip("\n").split("\x1f") + [""] * 5
    )[:5]
    parent_list = parents.split()
    changes = _changes(vault, full, parent_list)
    counts = _numstat(vault, full, [] if parent_list else ["--root"])
    files = [
        FileChange(
            path,
            kind,
            *counts.get(path, (None, None)),
            _patch(vault, full, parent_list, path),
        )
        for kind, path in changes[:MAX_FILES]
    ]
    return CommitDetails(
        sha=h,
        subject=subject,
        author=author,
        at=at,
        parents=parent_list,
        files=files,
        more_files=max(0, len(changes) - MAX_FILES),
        undo_note=_undo_note(parent_list, _targets(changes)),
    )


def undo_commit(
    vault: Vault, sha: str, *, refresh: bool = True
) -> tuple[str, list[str]]:
    """Commit the reverse of ``sha`` (``raw/`` kept, generated files rebuilt);
    return the new commit's sha and any warnings from regenerating.

    Raises ``HistoryError`` when it cannot be undone. Then nothing changed:
    no commit, no file touched (the owner's own edits included)."""
    from fathom.core.derived import refresh_derived

    with vault.lock():
        full = resolve_commit(vault, sha)
        meta = _git(vault, "show", "-s", "--format=%P%x1f%s", full).stdout.rstrip("\n")
        parents_s, _, subject = meta.partition("\x1f")
        parents = parents_s.split()
        targets = _targets(_changes(vault, full, parents))
        note = _undo_note(parents, targets)
        if note is not None:
            raise HistoryError(f"cannot undo {sha[:7]}: {note}")
        patch = _git(
            vault,
            "diff",
            "--binary",
            "--no-renames",
            parents[0],
            full,
            "--",
            *(f":(literal){p}" for p in targets),
        ).stdout
        # Check before changing anything: against HEAD, and against the files
        # as they are now (the owner's uncommitted edits).
        for where in (["--cached"], []):
            check = _git(
                vault, "apply", "-R", "--check", *where, check=False, input=patch
            )
            if check.returncode != 0:
                raise HistoryError(
                    f"cannot undo {sha[:7]}: later changes touch the same lines "
                    "(undo those first, or edit the page)"
                    if "patch does not apply" in check.stderr
                    or "already exists" in check.stderr
                    or "does not exist" in check.stderr
                    else f"cannot undo {sha[:7]}: {check.stderr.strip()[:300]}"
                )
        vault.commit_owner_edits()  # the owner's own edits keep their own commit
        touched = list(targets)
        try:
            _git(vault, "apply", "-R", "--index", input=patch)
            warnings: list[str] = []
            if refresh:
                warnings = refresh_derived(vault, set(targets))
                touched += [
                    p
                    for p in vault.changed_paths()
                    if p.startswith(GENERATED) or p.startswith("wiki/")
                ]
            new = vault.commit(f"undo: {subject} ({full[:7]})")
        except BaseException:
            _restore(vault, touched)
            raise
        if new is None:
            raise HistoryError(f"undoing {sha[:7]} changes nothing now")
        return new, warnings


def _restore(vault: Vault, paths: list[str]) -> None:
    """Put ``paths`` back as HEAD has them (index and files); a path HEAD
    lacks is removed. Nothing else is touched (an open capture stays)."""
    for path in dict.fromkeys(paths):
        spec = f":(literal){path}"
        if _git(vault, "cat-file", "-e", f"HEAD:{path}", check=False).returncode == 0:
            _git(vault, "checkout", "-q", "HEAD", "--", spec, check=False)
        else:
            _git(
                vault,
                "rm",
                "-q",
                "--cached",
                "-f",
                "--ignore-unmatch",
                "--",
                spec,
                check=False,
            )
            (vault.root / path).unlink(missing_ok=True)
