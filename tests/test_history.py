"""What a vault commit changed, and undoing it (Activity screen). Offline."""

# ruff: noqa: F811
from __future__ import annotations

import subprocess

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env as base_env  # noqa: F401

from fathom.core.capture import Capture
from fathom.core.history import HistoryError, commit_details, undo_commit
from fathom.core.secrets import set_secret
from fathom.core.vault import Vault
from fathom.web.app import create_app

TOKEN = "test-token-123456"
SECRET = "s3cr3t-value-98765"


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    return v


def write(v: Vault, rel: str, text: str) -> None:
    p = v.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def log(v: Vault) -> list[str]:
    out = subprocess.run(
        ["git", "log", "--format=%s"],
        cwd=v.root,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.splitlines()


def test_details_list_files_with_diffs(vault):
    write(vault, "wiki/concepts/a.md", "# A\n\none\n")
    write(vault, "raw/docs/src.md", "source\n")
    sha = vault.commit("agent: add a")
    d = commit_details(vault, sha[:8])
    assert d.sha == sha and d.subject == "agent: add a"
    files = {f.path: f for f in d.files}
    assert files["wiki/concepts/a.md"].status == "A"
    assert files["wiki/concepts/a.md"].added == 3
    assert "+one" in files["wiki/concepts/a.md"].patch
    assert d.undo_note is None


def test_bad_or_unknown_ids_are_refused(vault):
    for bad in ("HEAD", "main", "--all", "zzzzzzz", "abc"):
        with pytest.raises(HistoryError):
            commit_details(vault, bad)
    first = subprocess.run(
        ["git", "rev-list", "--max-parents=0", "HEAD"],
        cwd=vault.root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    d = commit_details(vault, first)
    assert d.undo_note == "the vault's first commit cannot be undone"
    with pytest.raises(HistoryError, match="first commit"):
        undo_commit(vault, first)


def test_undo_reverses_wiki_changes_and_keeps_sources(vault):
    write(vault, "wiki/concepts/a.md", "# A\n\none\n")
    vault.commit("owner edits")
    write(vault, "wiki/concepts/a.md", "# A\n\ntwo\n")
    write(vault, "wiki/concepts/b.md", "# B\n")
    write(vault, "raw/email/mail.md", "an email\n")
    sha = vault.commit("agent: turn")
    new, _warnings = undo_commit(vault, sha)
    assert (vault.root / "wiki/concepts/a.md").read_text() == "# A\n\none\n"
    assert not (vault.root / "wiki/concepts/b.md").exists()
    assert (vault.root / "raw/email/mail.md").read_text() == "an email\n"
    assert log(vault)[0] == f"undo: agent: turn ({sha[:7]})"
    assert not vault.is_dirty()
    # an undo can itself be undone
    undo_commit(vault, new)
    assert (vault.root / "wiki/concepts/b.md").exists()


def test_a_source_only_commit_cannot_be_undone(vault):
    write(vault, "raw/docs/x.md", "x\n")
    sha = vault.commit("fathom: save source")
    assert (
        commit_details(vault, sha).undo_note
        == "it only changed sources in raw/ or generated files"
    )


def test_conflicting_later_changes_leave_everything_as_it_was(vault):
    write(vault, "wiki/concepts/a.md", "# A\n\none\n")
    sha = vault.commit("agent: one")
    write(vault, "wiki/concepts/a.md", "# A\n\none, then two\n")
    vault.commit("owner edits")
    head = vault.head()
    write(vault, "wiki/concepts/mine.md", "# Mine\n")  # uncommitted owner edit
    with pytest.raises(HistoryError, match="later changes touch the same lines"):
        undo_commit(vault, sha)
    # nothing changed: no commit, not even of the owner's edit
    assert vault.head() == head
    assert vault.changed_paths() == {"wiki/concepts/mine.md"}


def test_owner_edits_and_an_open_capture_survive_an_undo(vault):
    write(vault, "wiki/concepts/a.md", "# A\n")
    sha = vault.commit("agent: a")
    write(vault, "wiki/concepts/mine.md", "# Mine\n")  # not committed yet
    cap = Capture.start(vault, "Standup", [])
    cap.append("first line")
    undo_commit(vault, sha)
    assert (vault.root / "wiki/concepts/mine.md").exists()
    assert "first line" in cap.path.read_text()
    subjects = log(vault)
    assert subjects[0].startswith("undo: agent: a") and subjects[1] == "owner edits"


# -- the web API --------------------------------------------------------------------


@pytest.fixture
def env(base_env):
    return base_env


@pytest.fixture
def client(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        yield c


def test_web_shows_a_commit_masked_and_undoes_it(env, client):
    v = Vault(env.vault)
    set_secret(env.home, "CRM_TOKEN", SECRET)
    write(v, "wiki/concepts/leak.md", f"# Leak\n\ntoken {SECRET}\n")
    sha = v.commit("agent: leak")
    r = client.get(f"/api/commits/{sha}")
    assert r.status_code == 200, r.text
    assert SECRET not in r.text and "token ***" in r.text
    assert r.json()["can_undo"] is True
    assert client.get("/api/commits/nothere1").status_code == 404
    u = client.post(f"/api/commits/{sha}/undo")
    assert u.status_code == 200, u.text
    assert not (env.vault / "wiki/concepts/leak.md").exists()
    again = client.post(f"/api/commits/{sha}/undo")
    assert again.status_code == 409
    assert client.post("/api/commits/1234567/undo").status_code == 409


def test_a_long_diff_is_masked_before_it_is_cut(env, client):
    from fathom.web.app import PATCH_LEN

    v = Vault(env.vault)
    set_secret(env.home, "CRM_TOKEN", SECRET)
    # Where the file's text starts in its diff (same-length path, same header).
    write(v, "wiki/concepts/long1.md", "MARK")
    probe = commit_details(v, v.commit("probe")).files[0].patch
    start = probe.index("MARK")
    # Put the secret across the cut, 8 characters before it.
    body = "x" * (PATCH_LEN - start - 8) + SECRET + "y" * 500
    write(v, "wiki/concepts/long2.md", body)
    sha = v.commit("agent: long")
    patch = commit_details(v, sha).files[0].patch
    assert patch.index(SECRET) == PATCH_LEN - 8  # unmasked, it would straddle
    text = client.get(f"/api/commits/{sha}").text
    assert SECRET[:8] not in text


def test_undo_needs_the_token(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        assert c.post("/api/commits/1234567/undo").status_code == 401


def test_generated_files_are_rebuilt_not_reversed(vault):
    write(vault, "wiki/concepts/a.md", "# A\n")
    write(vault, "wiki/actions.md", "generated 1\n")
    sha = vault.commit("agent: one")
    write(vault, "wiki/actions.md", "generated 2\n")  # a later turn regenerates it
    write(vault, "wiki/concepts/b.md", "# B\n")
    vault.commit("agent: two")
    undo_commit(vault, sha, refresh=False)
    assert not (vault.root / "wiki/concepts/a.md").exists()
    assert (vault.root / "wiki/actions.md").read_text() == "generated 2\n"


def test_sources_with_any_name_are_kept(vault):
    write(vault, "wiki/concepts/a.md", "# A\n")
    write(vault, "raw/docs/Café notes.md", "source\n")
    sha = vault.commit("agent: ingest")
    d = commit_details(vault, sha)
    assert {f.path for f in d.files} == {"wiki/concepts/a.md", "raw/docs/Café notes.md"}
    assert all(f.patch for f in d.files)
    undo_commit(vault, sha)
    assert (vault.root / "raw/docs/Café notes.md").read_text() == "source\n"
    assert not (vault.root / "wiki/concepts/a.md").exists()


def test_a_failure_after_applying_puts_everything_back(vault, monkeypatch):
    from fathom.core import derived

    write(vault, "wiki/concepts/a.md", "# A\n")
    sha = vault.commit("agent: a")
    head = vault.head()

    def boom(*a, **k):
        raise RuntimeError("refresh failed")

    monkeypatch.setattr(derived, "refresh_derived", boom)
    with pytest.raises(RuntimeError):
        undo_commit(vault, sha)
    assert vault.head() == head and not vault.is_dirty()
    assert (vault.root / "wiki/concepts/a.md").exists()
