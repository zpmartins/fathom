import subprocess
from datetime import date

import pytest

from fathom.core.vault import Vault, VaultError, slugify_title

FOLDERS = [
    "raw/meetings",
    "raw/email",
    "raw/docs",
    "raw/corporate",
    "raw/assets",
    "wiki/sources",
    "wiki/meetings",
    "wiki/people",
    "wiki/orgs",
    "wiki/initiatives",
    "wiki/platforms",
    "wiki/concepts",
    "wiki/analyses",
    "wiki/systems",
    "graph",
]


@pytest.fixture(autouse=True)
def isolated_git(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k in (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
        "EMAIL",
    ):
        monkeypatch.delenv(k, raising=False)


def git(root, *args):
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


def make(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    return v


def test_init_creates_layout_and_commit(tmp_path):
    v = make(tmp_path)
    for p in [
        "AGENTS.md",
        "wiki/index.md",
        "wiki/log.md",
        "wiki/overview.md",
        ".gitignore",
        *FOLDERS,
    ]:
        assert (v.root / p).exists(), p
    assert ".index/" in (v.root / ".gitignore").read_text()
    assert not v.is_dirty()
    assert git(v.root, "log", "-1", "--format=%s") == "vault: init"
    assert git(v.root, "branch", "--show-current") == "main"
    assert git(v.root, "ls-files", "raw/email/.gitkeep") == "raw/email/.gitkeep"


def test_init_idempotent_keeps_user_files(tmp_path):
    v = make(tmp_path)
    (v.root / "AGENTS.md").write_text("mine\n")
    v.commit("edit")
    v.init()
    assert (v.root / "AGENTS.md").read_text() == "mine\n"
    assert git(v.root, "rev-list", "--count", "HEAD") == "2"


def test_save_source_never_overwrites(tmp_path):
    v = make(tmp_path)
    d = date(2026, 12, 4)
    a = v.save_source("email", "Hi", "1", today=d)
    b = v.save_source("email", "Hi", "2", today=d)
    assert a.name == "2026-12-04-hi.md" and b.name == "2026-12-04-hi-2.md"
    assert "1" in a.read_text()
    assert (
        'title: "Hi"' in a.read_text()
        and 'kind: "email"' in a.read_text()
        and "saved: 2026-12-04" in a.read_text()
    )
    c = v.save_source("email", "Hi", "3", today=d)
    assert c.name == "2026-12-04-hi-3.md"


@pytest.mark.parametrize("kind", ["../wiki", "a/b", "..", "", "Raw Docs", "/abs"])
def test_save_source_rejects_bad_kind(tmp_path, kind):
    v = make(tmp_path)
    with pytest.raises(ValueError):
        v.save_source(kind, "x", "y")


def test_ingest_file_never_overwrites(tmp_path):
    v = make(tmp_path)
    src = tmp_path / "note.txt"
    src.write_text("one")
    a = v.ingest_file(src)
    src.write_text("two")
    b = v.ingest_file(src)
    assert a.parent == v.root / "raw/docs" and a.name == "note.txt"
    assert b.name == "note-2.txt"
    assert a.read_text() == "one" and b.read_text() == "two"


def test_slug_non_ascii():
    assert slugify_title("Reunião com João Conceição") == "reuniao-com-joao-conceicao"
    assert len(slugify_title("a " * 100)) <= 80


def test_owner_edits_commit(tmp_path):
    v = make(tmp_path)
    assert v.commit_owner_edits() is None
    (v.root / "wiki/x.md").write_text("x\n")
    assert v.is_dirty()
    sha = v.commit_owner_edits()
    assert sha and git(v.root, "log", "-1", "--format=%s") == "owner edits"
    assert git(v.root, "rev-parse", "HEAD") == sha
    assert v.commit("nothing") is None


def test_append_log_format(tmp_path):
    v = make(tmp_path)
    v.append_log("ingest", "Doc A", today=date(2026, 12, 4))
    v.append_log("query", "Q", body="answer", today=date(2026, 12, 5))
    text = (v.root / "wiki/log.md").read_text()
    assert "## [2026-12-04] ingest | Doc A\n" in text
    assert text.endswith("## [2026-12-05] query | Q\n\nanswer\n")


def test_append_log_creates_missing_and_fixes_newline(tmp_path):
    v = make(tmp_path)
    log = v.root / "wiki/log.md"
    log.write_text("no newline")
    v.append_log("a", "b", today=date(2026, 1, 1))
    assert log.read_text().startswith("no newline\n")
    log.unlink()
    v.append_log("a", "b", today=date(2026, 1, 1))
    assert log.read_text().endswith("## [2026-01-01] a | b\n")


def test_not_a_git_repo_error(tmp_path):
    with pytest.raises(VaultError, match="is not a git repository; run `fathom init`"):
        Vault(tmp_path).commit("x")


def test_save_source_title_with_colon_is_valid_yaml(tmp_path):
    import yaml

    v = make(tmp_path)
    p = v.save_source("docs", 'Plan: "Q1"', "body", today=date(2026, 12, 4))
    meta = yaml.safe_load(p.read_text().split("---")[1])
    assert meta["title"] == 'Plan: "Q1"' and meta["saved"] == date(2026, 12, 4)


def test_init_on_dirty_repo_does_not_commit_owner_edits(tmp_path):
    v = make(tmp_path)
    (v.root / "wiki/x.md").write_text("x\n")
    v.init()
    assert git(v.root, "log", "-1", "--format=%s") == "vault: init"
    assert git(v.root, "rev-list", "--count", "HEAD") == "1"
    assert v.is_dirty()
    v.commit_owner_edits()
    assert git(v.root, "log", "-1", "--format=%s") == "owner edits"


def test_init_existing_dir_does_not_commit_env(tmp_path):
    root = tmp_path / "v"
    root.mkdir()
    (root / ".env").write_text("SECRET=1\n")
    (root / ".gitignore").write_text("*.tmp")
    (root / "keep.md").write_text("k\n")
    v = Vault(root)
    v.init()
    tracked = git(root, "ls-files").splitlines()
    assert ".env" not in tracked and "keep.md" in tracked
    ignore = (root / ".gitignore").read_text().splitlines()
    assert (
        "*.tmp" in ignore
        and ".index/" in ignore
        and ".env" in ignore
        and ".DS_Store" in ignore
    )


def test_ingest_failure_leaves_no_reserved_file(tmp_path):
    v = make(tmp_path)
    with pytest.raises(OSError):
        v.ingest_file(tmp_path / "missing.txt")
    assert [p.name for p in (v.root / "raw/docs").iterdir()] == [".gitkeep"]


def test_save_source_failure_leaves_no_reserved_file(tmp_path):
    v = make(tmp_path)
    with pytest.raises(UnicodeEncodeError):
        v.save_source("docs", "T", "bad \ud800", today=date(2026, 12, 4))
    assert [p.name for p in (v.root / "raw/docs").iterdir()] == [".gitkeep"]


# ---- final review I4: raw frontmatter strings keep their type ----


def _front(path):
    import yaml

    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text.split("---\n")[1])


@pytest.mark.parametrize(
    "title",
    ["No", "yes", "2026-12-04", "null", "~", "123", "1.5", "true", "a: b", "#x"],
)
def test_save_source_title_round_trips_as_string(tmp_path, title):
    v = make(tmp_path)
    p = v.save_source("docs", title, "body", today=date(2026, 12, 4))
    fm = _front(p)
    assert fm["title"] == title and isinstance(fm["title"], str)
    assert fm["kind"] == "docs"
    assert fm["saved"] == date(2026, 12, 4)


@pytest.mark.parametrize("kind", ["no", "null", "123", "true"])
def test_save_source_kind_round_trips_as_string(tmp_path, kind):
    v = make(tmp_path)
    fm = _front(v.save_source(kind, "t", "b", today=date(2026, 12, 4)))
    assert fm["kind"] == kind


def test_save_source_non_ascii_title(tmp_path):
    v = make(tmp_path)
    p = v.save_source("people", "João Conceição", "b", today=date(2026, 12, 4))
    assert p.name == "2026-12-04-joao-conceicao.md" and p.name.isascii()
    assert _front(p)["title"] == "João Conceição"
    assert 'title: "João Conceição"' in p.read_text(encoding="utf-8")


# ---- cross-process lock (serve and chat share the vault) ----

_HOLDER = """
import sys, time
from pathlib import Path
from fathom.core.vault import Vault
with Vault(Path(sys.argv[1])).lock():
    print("locked", flush=True)
    sys.stdin.read()  # hold until the test closes stdin
"""


def _hold_in_other_process(root):
    import sys

    proc = subprocess.Popen(
        [sys.executable, "-c", _HOLDER, str(root)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout.readline().strip() == "locked"
    return proc


def test_lock_waits_for_another_process(tmp_path):
    import threading

    v = Vault(tmp_path / "v")
    v.init()
    proc = _hold_in_other_process(v.root)
    waited, got = threading.Event(), threading.Event()

    def take():
        with v.lock(on_wait=waited.set):
            got.set()

    t = threading.Thread(target=take)
    t.start()
    try:
        assert waited.wait(10)
        assert not got.wait(0.3)  # still held by the other process
        (v.root / "a.md").write_text("a")
        # a commit from this process waits too, rather than sweeping files
        # the other process is still writing into its own commit
    finally:
        proc.stdin.close()
        proc.wait(10)
    t.join(10)
    assert got.is_set()


def test_commit_waits_for_another_process(tmp_path):
    import threading

    v = Vault(tmp_path / "v")
    v.init()
    proc = _hold_in_other_process(v.root)
    (v.root / "a.md").write_text("a")
    done = threading.Event()
    t = threading.Thread(target=lambda: (v.commit("mine"), done.set()))
    t.start()
    try:
        assert not done.wait(0.5)
    finally:
        proc.stdin.close()
        proc.wait(10)
    t.join(10)
    assert done.is_set()
    assert v._run("log", "-1", "--format=%s") == "mine"


def test_lock_is_reentrant_and_released(tmp_path):
    import fcntl
    import os

    v = Vault(tmp_path / "v")
    v.init()
    lock_file = v.root / ".git" / "fathom.lock"

    def free() -> bool:
        fd = os.open(lock_file, os.O_RDWR | os.O_CREAT)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
        finally:
            os.close(fd)

    with v.lock():
        with v.lock():  # nested: no deadlock
            (v.root / "a.md").write_text("a")
            assert v.commit("inner")
        assert not free()
    assert free()
    assert not v.is_dirty()
    assert "fathom.lock" not in v._run("status", "--porcelain", "--ignored")


def test_lock_serialises_threads(tmp_path):
    import threading
    import time

    v = Vault(tmp_path / "v")
    v.init()
    inside, overlap = [], []

    def work():
        with v.lock():
            inside.append(1)
            if len(inside) > 1:
                overlap.append(1)
            time.sleep(0.05)
            inside.pop()

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert overlap == []


def test_open_captures_stay_out_of_commits_until_sealed(tmp_path):
    from fathom.core.capture import Capture, seal_and_commit

    v = Vault(tmp_path / "v")
    v.init()
    cap = Capture.start(v, "Sync")
    cap.append("first line")
    (v.root / "wiki").mkdir(exist_ok=True)
    (v.root / "wiki" / "a.md").write_text("a\n", encoding="utf-8")
    assert v.commit("other work")
    files = git(v.root, "ls-files")
    assert "wiki/a.md" in files and cap.path.name not in files
    # nothing else to commit: no empty commit, and no error
    assert v.commit("again") is None
    seal_and_commit(v, cap)
    assert cap.path.name in git(v.root, "ls-files")
    assert git(v.root, "log", "-1", "--format=%s") == "fathom: meeting capture Sync"


def test_an_open_capture_with_a_long_header_stays_out(tmp_path):
    from fathom.core.capture import Capture

    v = Vault(tmp_path / "v")
    v.init()
    people = [f"Attendee number {n:03d} with a long name" for n in range(150)]
    cap = Capture.start(v, "Big", people)
    assert cap.path.stat().st_size > 4096
    (v.root / "wiki").mkdir(exist_ok=True)
    (v.root / "wiki" / "a.md").write_text("a\n", encoding="utf-8")
    v.commit("other work")
    assert cap.path.name not in git(v.root, "ls-files")


def test_ending_a_meeting_keeps_owner_edits_in_their_own_commit(tmp_path):
    from fathom.core.capture import Capture, seal_and_commit

    v = Vault(tmp_path / "v")
    v.init()
    cap = Capture.start(v, "Sync")
    (v.root / "wiki").mkdir(exist_ok=True)
    (v.root / "wiki" / "mine.md").write_text("mine\n", encoding="utf-8")
    seal_and_commit(v, cap)
    log = git(v.root, "log", "-2", "--format=%s").splitlines()
    assert log == ["fathom: meeting capture Sync", "owner edits"]
    shown = git(v.root, "show", "--name-only", "--format=", "HEAD")
    assert "wiki/mine.md" not in shown


def test_head_is_none_before_the_first_commit_then_the_latest_sha(tmp_path):
    """C4/T13: Vault.head() on its own."""
    root = tmp_path / "bare"
    root.mkdir()
    git(root, "init", "-q")
    v = Vault(root)
    assert v.head() is None
    v2 = make(tmp_path)
    assert v2.head() == git(v2.root, "rev-parse", "HEAD")
    (v2.root / "wiki" / "note.md").write_text("x\n", encoding="utf-8")
    sha = v2.commit("a note")
    assert sha and v2.head() == git(v2.root, "rev-parse", "HEAD")

