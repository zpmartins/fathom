"""Importing a notes archive (F-017): planning, copying, ingest state, CLI, web. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import io
import os
import shutil
import stat
import subprocess
import zipfile

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from test_mcp_agents import call
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import importer
from fathom.core.importer import ImportError_, plan_import, run_import
from fathom.core.secrets import set_secret
from fathom.core.vault import Vault
from fathom.web.app import create_app

TOKEN = "test-token-123456"
SECRET = "sk-live-abcdef123456"
runner = CliRunner()


@pytest.fixture
def env(base_env):
    return base_env


def write(root, rel: str, text: str | bytes = "x\n") -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        p.write_bytes(text)
    else:
        p.write_text(text, encoding="utf-8")


def make_zip(
    files: dict[str, str | bytes], links: dict[str, str] | None = None
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
        for name, target in (links or {}).items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, target)
    return buf.getvalue()


def subjects(vault) -> list[str]:
    out = subprocess.run(
        ["git", "log", "--format=%s"],
        cwd=vault,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.splitlines()


# -- planning -------------------------------------------------------------------------


def test_plan_obsidian_vault(tmp_path):
    src = tmp_path / "My Vault"
    write(src, ".obsidian/app.json", "{}")
    write(src, ".trash/old.md")
    write(src, "Daily/2026-01-02.md", "# Jan 2\n")
    write(src, "People/Ana Silva.md", "Ana\n")
    write(src, "assets/diagram.png", b"\x89PNG")
    write(src, "notes.txt", "plain text\n")
    write(src, "tool.exe", b"MZ")
    write(src, ".hidden.md")
    plan = plan_import(src)
    assert plan.style == "obsidian" and plan.name == "My Vault"
    targets = {i.target: i.kind for i in plan.items}
    assert targets == {
        "Daily/2026-01-02.md": "note",
        "People/Ana Silva.md": "note",
        "assets/diagram.png": "attachment",
        "notes.md": "note",
    }
    assert [s["path"] for s in plan.skipped] == ["tool.exe"]
    info = plan.summary()
    assert info["notes"] == 3 and info["attachments"] == 1


def test_plan_notion_export_strips_ids(tmp_path):
    hexid = "0123456789abcdef0123456789abcdef"
    data = make_zip(
        {
            f"Workspace {hexid}.md": "# Workspace\n",
            f"Workspace {hexid}/Roadmap {hexid}.md": "# Roadmap\n",
            f"Workspace {hexid}/Roadmap {hexid}/chart.png": b"img",
        }
    )
    z = tmp_path / "Export-abc.zip"
    z.write_bytes(data)
    plan = plan_import(z)
    assert plan.style == "notion" and plan.name == "Export-abc"
    assert sorted(i.target for i in plan.items) == [
        "Workspace.md",
        "Workspace/Roadmap.md",
        "Workspace/Roadmap/chart.png",
    ]


def test_plain_markdown_and_name_clashes(tmp_path):
    src = tmp_path / "notes"
    write(src, "a.md")
    write(src, "a.txt")
    write(src, "A.markdown")
    plan = plan_import(src)
    assert plan.style == "markdown"
    # names that differ only in case would clash on macOS and Windows
    assert [i.target for i in plan.items] == ["A.md", "a-2.md", "a-3.md"]


def test_a_zip_of_one_folder_drops_that_folder(tmp_path):
    z = tmp_path / "Brain.zip"
    z.write_bytes(make_zip({"Brain/a.md": "x", "Brain/sub/b.md": "y"}))
    assert sorted(i.target for i in plan_import(z).items) == ["a.md", "sub/b.md"]
    z.write_bytes(make_zip({"Brain/a.md": "x", "top.md": "y"}))
    assert sorted(i.target for i in plan_import(z).items) == ["Brain/a.md", "top.md"]


def test_a_folder_keeps_its_only_subfolder(tmp_path):
    src = tmp_path / "Work"
    write(src, ".obsidian/app.json", "{}")
    write(src, "Journal/2024-01-01.md")
    assert [i.target for i in plan_import(src).items] == ["Journal/2024-01-01.md"]


def test_notion_with_many_images_and_dotted_titles(tmp_path):
    hexid = "0123456789abcdef0123456789abcdef"
    files: dict[str, str | bytes] = {f"v1.2 Plan {hexid}.md": "# Plan\n"}
    for n in range(6):
        files[f"v1.2 Plan {hexid}/image {n}.png"] = b"img"
    files[f"v1.2 Plan {hexid}/Notes {hexid}.md"] = "x"
    z = tmp_path / "export.zip"
    z.write_bytes(make_zip(files))
    plan = plan_import(z)
    assert plan.style == "notion"
    targets = {i.target for i in plan.items}
    assert "v1.2 Plan.md" in targets and "v1.2 Plan/Notes.md" in targets
    assert "v1.2 Plan/image 0.png" in targets


def test_unreadable_zip_entries(tmp_path):
    z = tmp_path / "enc.zip"
    z.write_bytes(make_zip({"a.md": "x", "b.md": "y"}))
    data = bytearray(z.read_bytes())
    # mark b.md as encrypted (general purpose flag bit 0) in the central directory
    cd = data.rfind(b"PK\x01\x02")
    data[cd + 8] |= 0x1
    z.write_bytes(bytes(data))
    plan = plan_import(z)
    assert [i.target for i in plan.items] == ["a.md"]
    assert plan.skipped == [{"path": "b.md", "reason": "encrypted (not readable)"}]
    plan.close()
    # a corrupt entry is a clear error, not a crash
    z.write_bytes(make_zip({"a.md": "hello world " * 10}))
    data = bytearray(z.read_bytes())
    data[data.find(b"hello")] ^= 0xFF
    z.write_bytes(bytes(data))
    with pytest.raises(ImportError_, match="cannot be read"):
        plan_import(z, ["unrelated-secret"])


def test_zip_with_unsafe_paths_is_refused(tmp_path):
    for bad in (
        "../evil.md",
        "/etc/x.md",
        "a/../../b.md",
        "C:/x.md",
        "a\\..\\..\\b.md",
    ):
        z = tmp_path / "bad.zip"
        z.write_bytes(make_zip({bad: "x"}))
        with pytest.raises(ImportError_, match="unsafe path"):
            plan_import(z)


def test_links_are_skipped_not_followed(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("private\n", encoding="utf-8")
    src = tmp_path / "notes"
    write(src, "real.md")
    os.symlink(outside, src / "link.md")
    os.symlink(tmp_path, src / "dirlink")
    plan = plan_import(src)
    assert [i.target for i in plan.items] == ["real.md"]
    assert {s["path"] for s in plan.skipped} == {"link.md", "dirlink"}

    z = tmp_path / "links.zip"
    z.write_bytes(make_zip({"ok.md": "x"}, links={"evil.md": "/etc/passwd"}))
    plan = plan_import(z)
    assert [i.target for i in plan.items] == ["ok.md"]
    assert plan.skipped == [{"path": "evil.md", "reason": "a link (not followed)"}]


def test_notes_holding_a_secret_are_skipped(tmp_path):
    src = tmp_path / "notes"
    write(src, "keys.md", f"token: {SECRET}\n")
    write(src, "fine.md", "nothing here\n")
    write(src, "table.csv", f"name,key\napi,{SECRET}\n")
    write(src, "pic.png", SECRET.encode())  # binary attachments are not read
    plan = plan_import(src, [SECRET])
    assert [i.target for i in plan.items] == ["fine.md", "pic.png"]
    assert {s["path"] for s in plan.skipped} == {"keys.md", "table.csv"}
    assert SECRET not in str(plan.summary())


def test_size_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(importer, "MAX_FILE_BYTES", 10)
    src = tmp_path / "notes"
    write(src, "big.md", "x" * 20)
    write(src, "small.md", "x")
    plan = plan_import(src)
    assert [i.target for i in plan.items] == ["small.md"]
    assert plan.skipped == [{"path": "big.md", "reason": "larger than 20 MB"}]


def test_not_an_archive(tmp_path):
    f = tmp_path / "x.md"
    f.write_text("x", encoding="utf-8")
    with pytest.raises(ImportError_, match="folder or a .zip"):
        plan_import(f)


# -- importing and ingest state -----------------------------------------------------


def test_run_import_copies_commits_and_tracks_notes(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    vault = Vault(tmp_path / "vault")
    vault.init()
    write(vault.root, "wiki/mine.md", "owner edit\n")  # uncommitted owner edit
    src = tmp_path / "Team Notes"
    write(src, "one.md", "# One\n")
    write(src, "sub/two.txt", "two\n")
    write(src, "img.png", b"\x89PNG")
    result = run_import(home, vault, plan_import(src))
    assert result["batch"] == "team-notes" and result["notes"] == 2
    assert (vault.root / "raw/imports/team-notes/sub/two.md").read_text() == "two\n"
    assert subjects(vault.root)[:2] == [
        "import: 2 notes from Team Notes (markdown)",
        "owner edits",
    ]
    rows = importer.batches(home, vault)
    assert rows[0]["pending"] == [
        "raw/imports/team-notes/one.md",
        "raw/imports/team-notes/sub/two.md",
    ]
    # a duplicate of the same archive gets its own folder
    again = run_import(home, vault, plan_import(src), "duplicate")
    assert again["batch"] == "team-notes-2"

    # ingest bookkeeping: the oldest import first, one fixed thread per note
    batch, note, tid, _ = importer.claim_next(home, vault)
    assert (batch, note) == ("team-notes", "raw/imports/team-notes/one.md")
    assert tid == importer.thread_for(note)
    # a claimed note is not handed out twice (the CLI and the web UI at once)
    other = importer.claim_next(home, vault)
    assert other[1] == "raw/imports/team-notes/sub/two.md"
    # failed: released and handed out again; waiting: kept; done: counted
    assert importer.finish_turn(home, other[2], "failed") == other[1]
    assert importer.claim_next(home, vault)[1] == other[1]
    assert importer.finish_turn(home, tid, "waiting") == note
    assert importer.finish_turn(home, tid, "done") == note
    assert importer.finish_turn(home, "other-thread", "done") is None
    rows = {b["batch"]: b for b in importer.batches(home, vault)}
    assert rows["team-notes"]["done"] == 1
    assert rows["team-notes"]["waiting"] == [other[1]]
    # every note of the first import is done or claimed: the second is next
    assert importer.claim_next(home, vault)[0] == "team-notes-2"
    with pytest.raises(ImportError_, match="being ingested or waiting"):
        importer.claim_next(home, vault, "team-notes")
    # an old claim runs out
    monkey = importer.CLAIM_TTL_S
    try:
        importer.CLAIM_TTL_S = -1
        assert importer.claim_next(home, vault, "team-notes")[1] == other[1]
    finally:
        importer.CLAIM_TTL_S = monkey
    # a note the owner deleted is not counted
    (vault.root / "raw/imports/team-notes/sub/two.md").unlink()
    importer.finish_turn(home, other[2], "failed")
    with pytest.raises(ImportError_, match="every imported note"):
        importer.claim_next(home, vault, "team-notes")
    with pytest.raises(ImportError_, match="no import named"):
        importer.claim_next(home, vault, "nope")


def test_nothing_to_import(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    vault = Vault(tmp_path / "vault")
    vault.init()
    src = tmp_path / "pics"
    write(src, "a.png", b"x")
    with pytest.raises(ImportError_, match="nothing to import"):
        run_import(home, vault, plan_import(src))
    assert not (vault.root / "raw/imports").exists()


# -- importing the same archive again -------------------------------------------------


@pytest.fixture
def kb(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    vault = Vault(tmp_path / "vault")
    vault.init()
    return home, vault


def brain(tmp_path, files: dict[str, str | bytes], name: str = "Brain"):
    """A folder that holds exactly ``files``."""
    src = tmp_path / name
    if src.exists():
        shutil.rmtree(src)
    src.mkdir()
    for rel, text in files.items():
        write(src, rel, text)
    return src


def held(vault, batch: str = "brain") -> dict[str, str]:
    root = vault.root / "raw/imports" / batch
    return {
        p.relative_to(root).as_posix(): p.read_text(encoding="utf-8")
        for p in root.rglob("*")
        if p.is_file()
    }


def ingest_all(home, vault) -> None:
    while True:
        try:
            claim = importer.claim_next(home, vault)
        except ImportError_:
            return
        importer.finish_turn(home, claim.thread_id, "done")


def pending(home, vault, batch: str = "brain") -> list[str]:
    row = next(b for b in importer.batches(home, vault) if b["batch"] == batch)
    return [n.removeprefix(f"raw/imports/{batch}/") for n in row["pending"]]


OLD = {"a.md": "a\n", "b.md": "b\n", "gone.md": "gone\n", "img.png": "1"}
NEW = {"a.md": "a\n", "b.md": "b2\n", "new.md": "new\n", "img.png": "2"}


def test_a_repeat_is_never_copied_without_a_choice(kb, tmp_path):
    home, vault = kb
    run_import(home, vault, plan_import(brain(tmp_path, OLD)))
    head, state = vault.head(), importer.load_state(home)
    plan = plan_import(brain(tmp_path, NEW))
    with pytest.raises(importer.RepeatImport, match="imported before"):
        run_import(home, vault, plan)
    [r] = importer.find_repeats(home, vault, plan)
    assert (r["batch"], r["source"], r["match"]) == ("brain", "Brain", "name")
    zero = dict.fromkeys(
        ("new", "changed", "same", "yours", "both", "deleted", "removed"), 0
    )
    assert r["merge"] == zero | {"new": 1, "changed": 2, "same": 1}
    assert r["replace"] == zero | {
        "new": 1,
        "changed": 2,
        "same": 1,
        "removed": 1,
        "removed_sample": ["gone.md"],
    }
    assert vault.head() == head and importer.load_state(home) == state
    with pytest.raises(ImportError_, match="choose one of"):
        run_import(home, vault, plan, "overwrite")


def test_merge_adds_and_updates_and_removes_nothing(kb, tmp_path):
    home, vault = kb
    run_import(home, vault, plan_import(brain(tmp_path, OLD)))
    first = {n: importer.thread_for(f"raw/imports/brain/{n}") for n in ("a.md", "b.md")}
    ingest_all(home, vault)
    out = run_import(home, vault, plan_import(brain(tmp_path, NEW)), "merge")
    assert (out["batch"], out["to_ingest"]) == ("brain", 2)
    assert held(vault) == NEW | {"gone.md": "gone\n"}
    assert subjects(vault.root)[0] == "import: 3 notes from Brain merged into brain"
    # only what is new or changed is ingested, the changed note in a new
    # conversation that asks to update its pages
    assert pending(home, vault) == ["b.md", "new.md"]
    claim = importer.claim_next(home, vault)
    assert claim.note.endswith("/b.md") and claim.updated
    assert claim.thread_id != first["b.md"]
    assert "update the pages" in importer.ingest_prompt(claim.note, claim.updated)
    assert not importer.claim_next(home, vault).updated
    # the same once more: nothing to do, no commit
    head = vault.head()
    out = run_import(home, vault, plan_import(brain(tmp_path, NEW)), "merge")
    assert out["commit"] is None and vault.head() == head
    assert len(importer.batches(home, vault)) == 1


def test_merge_keeps_the_owners_edits_and_deletions(kb, tmp_path):
    home, vault = kb
    run_import(home, vault, plan_import(brain(tmp_path, OLD)))
    root = vault.root / "raw/imports/brain"
    write(root, "a.md", "my a\n")  # only the owner changed it
    write(root, "b.md", "my b\n")  # both changed it
    (root / "gone.md").unlink()  # deleted, unchanged in the archive
    src = brain(tmp_path, NEW | {"gone.md": "gone\n"})
    [r] = importer.find_repeats(home, vault, plan_import(src))
    assert (r["merge"]["yours"], r["merge"]["both"], r["merge"]["deleted"]) == (1, 1, 1)
    assert r["replace"]["yours"] == 2
    out = run_import(home, vault, plan_import(src), "merge")
    got = held(vault)
    [copy] = [n for n in got if "(imported " in n]
    assert copy.startswith("b (imported ") and got.pop(copy) == "b2\n"
    assert got == {
        "a.md": "my a\n",
        "b.md": "my b\n",
        "new.md": "new\n",
        "img.png": "2",
    }
    assert out["to_ingest"] == 2 and copy in pending(home, vault)
    # the owner's edits were committed on their own first
    assert subjects(vault.root)[1] == "owner edits"
    # merging it again makes no second copy
    out = run_import(home, vault, plan_import(src), "merge")
    assert out["commit"] is None and held(vault) == got | {copy: "b2\n"}


def test_replace_makes_the_folder_match_the_archive(kb, tmp_path):
    home, vault = kb
    old = OLD | {"sub/deep/x.md": "x\n"}
    run_import(home, vault, plan_import(brain(tmp_path, old)))
    ingest_all(home, vault)
    root = vault.root / "raw/imports/brain"
    write(root, "b.md", "my b\n")
    write(root, "mine.md", "the owner's own\n")
    out = run_import(home, vault, plan_import(brain(tmp_path, NEW)), "replace")
    assert out["counts"]["removed"] == 2
    # a file the owner added was never part of the import: it stays
    assert held(vault) == NEW | {"mine.md": "the owner's own\n"}
    assert not (root / "sub").exists()
    assert pending(home, vault) == ["b.md", "new.md"]
    assert subjects(vault.root)[:2] == [
        "import: 3 notes from Brain, replacing brain",
        "owner edits",
    ]
    # a note that comes back later is ingested again, as an update
    run_import(home, vault, plan_import(brain(tmp_path, OLD)), "replace")
    assert "gone.md" in pending(home, vault)
    claims = [importer.claim_next(home, vault) for _ in pending(home, vault)]
    assert [c.updated for c in claims if c.note.endswith("gone.md")] == [True]


def test_an_answer_about_the_old_text_does_not_finish_a_changed_note(kb, tmp_path):
    home, vault = kb
    run_import(home, vault, plan_import(brain(tmp_path, {"a.md": "1\n"})))
    old = importer.claim_next(home, vault)
    importer.finish_turn(home, old.thread_id, "waiting")
    run_import(home, vault, plan_import(brain(tmp_path, {"a.md": "2\n"})), "merge")
    assert importer.finish_turn(home, old.thread_id, "done") is None
    assert pending(home, vault) == ["a.md"]


def test_what_counts_as_a_repeat(kb, tmp_path):
    home, vault = kb
    run_import(home, vault, plan_import(brain(tmp_path, OLD)))

    def why(name, files):
        found = importer.find_repeats(
            home, vault, plan_import(brain(tmp_path, files, name))
        )
        return [r["match"] for r in found]

    assert why("brain (1)", {"z.md": "z"}) == ["name"]  # a second download
    assert why("Export 2", NEW | {"gone.md": "gone\n"}) == ["content"]
    assert why("Other", {"a.md": "a\n", "x.md": "x", "y.md": "y"}) == []
    # names with no Latin letters are told apart
    run_import(home, vault, plan_import(brain(tmp_path, {"q.md": "q"}, "日本")))
    assert why("中国", {"w.md": "w"}) == []
    # the newest of several is offered first, and --into can name another
    run_import(home, vault, plan_import(brain(tmp_path, OLD)), "duplicate")
    plan = plan_import(brain(tmp_path, NEW))
    names = [r["batch"] for r in importer.find_repeats(home, vault, plan)]
    assert names == ["brain-2", "brain"]
    assert run_import(home, vault, plan, "merge", "brain")["batch"] == "brain"
    assert held(vault, "brain-2") == OLD
    with pytest.raises(ImportError_, match="no import named"):
        run_import(home, vault, plan, "merge", "nope")
    # an import whose files are gone is not one to ask about
    shutil.rmtree(vault.root / "raw/imports/brain")
    shutil.rmtree(vault.root / "raw/imports/brain-2")
    assert importer.find_repeats(home, vault, plan) == []
    assert run_import(home, vault, plan, "merge")["batch"] == "brain-3"


def test_an_import_from_before_the_hashes_were_kept(kb, tmp_path):
    home, vault = kb
    run_import(home, vault, plan_import(brain(tmp_path, OLD)))
    state = importer.load_state(home)
    del state["batches"]["brain"]["files"]
    importer._save_state(home, state)
    write(vault.root, "raw/imports/brain/b.md", "my b\n")
    [r] = importer.find_repeats(home, vault, plan_import(brain(tmp_path, NEW)))
    assert (r["merge"]["changed"], r["merge"]["both"]) == (1, 1)  # img, b
    assert r["replace"]["removed"] == 1


def test_a_failed_merge_or_replace_leaves_everything(kb, tmp_path, monkeypatch):
    home, vault = kb
    run_import(home, vault, plan_import(brain(tmp_path, OLD)))
    state = importer.load_state(home)

    def fail(message):
        if message.startswith("import:"):
            raise OSError(28, "No space left on device")

    src = brain(tmp_path, NEW | {"deep/er/n.md": "n\n"})
    monkeypatch.setattr(vault, "commit", fail)
    for mode in ("merge", "replace"):
        with pytest.raises(ImportError_, match="nothing was imported"):
            run_import(home, vault, plan_import(src), mode)
        assert held(vault) == OLD
        assert not (vault.root / "raw/imports/brain/deep").exists()
    assert importer.load_state(home) == state
    assert not list(home.glob(".import-*"))


def test_nothing_is_written_through_a_link(kb, tmp_path):
    home, vault = kb
    run_import(home, vault, plan_import(brain(tmp_path, OLD)))
    root = vault.root / "raw/imports/brain"
    outside = tmp_path / "outside"
    write(outside, "b.md", "private\n")
    (root / "b.md").unlink()
    os.symlink(outside / "b.md", root / "b.md")
    os.symlink(outside, root / "sub")
    for files in (NEW, {"a.md": "a\n", "sub/b.md": "evil\n"}):
        for mode in ("merge", "replace"):
            with pytest.raises(ImportError_, match="is a link|unsafe target"):
                run_import(
                    home, vault, plan_import(brain(tmp_path, files)), mode, "brain"
                )
    assert (outside / "b.md").read_text() == "private\n"
    # so it is not offered, and importing still works, into a folder of its own
    plan = plan_import(brain(tmp_path, NEW))
    assert importer.find_repeats(home, vault, plan) == []
    assert run_import(home, vault, plan)["batch"] == "brain-2"


# -- CLI --------------------------------------------------------------------------------


def test_cli_dry_run_import_status_and_continue(env, tmp_path):
    src = tmp_path / "Brain"
    write(src, "alpha.md", "# Alpha\n")
    write(src, "beta.md", "# Beta\n")
    r = runner.invoke(app, ["import", "notes", str(src), "--dry-run"])
    assert r.exit_code == 0, r.output
    assert "2 notes" in r.output and "Dry run" in r.output
    assert not (env.vault / "raw/imports").exists()

    r = runner.invoke(app, ["import", "notes", str(src)])
    assert r.exit_code == 0, r.output
    assert "raw/imports/brain" in r.output
    r = runner.invoke(app, ["import", "status"])
    assert "0 of 2" in r.output

    env.model.script.extend([AIMessage("Alpha ingested"), AIMessage("Beta ingested")])
    r = runner.invoke(app, ["import", "continue", "--limit", "5"])
    assert r.exit_code == 0, r.output
    assert "Alpha ingested" in r.output and "Ingested 2 notes" in r.output
    assert "every imported note has been ingested" in r.output
    sent = str(env.model.seen[0][-1].content)
    assert "ingest /vault/raw/imports/brain/alpha.md" in sent
    r = runner.invoke(app, ["import", "status"])
    assert "2 of 2" in r.output
    r = runner.invoke(app, ["import", "continue"])
    assert r.exit_code == 1 and "every imported note" in r.output


def test_cli_asks_about_a_repeat(env, tmp_path):
    src = str(brain(tmp_path, OLD))
    assert runner.invoke(app, ["import", "notes", src]).exit_code == 0
    brain(tmp_path, NEW)
    r = runner.invoke(app, ["import", "notes", src, "--dry-run"])
    assert "Imported before: Brain" in r.output and "1 removed" in r.output
    # nobody to answer: nothing changes, and the message names the option
    r = runner.invoke(app, ["import", "notes", src])
    assert r.exit_code == 1 and "--again merge" in r.output
    r = runner.invoke(app, ["import", "notes", src], input="cancel\n")
    assert r.exit_code == 0 and "nothing was copied" in r.output
    r = runner.invoke(app, ["import", "notes", src], input="what\nMerge\n")
    assert r.exit_code == 0, r.output
    assert "Type merge" in r.output and "1 new, 2 changed" in r.output
    r = runner.invoke(app, ["import", "notes", src, "--again", "merge"])
    assert "up to date" in r.output
    r = runner.invoke(app, ["import", "notes", src, "--again", "replace"])
    assert "1 removed" in r.output
    r = runner.invoke(app, ["import", "notes", src, "--again", "duplicate"])
    assert "raw/imports/brain-2" in r.output
    for args in (["--again", "x"], ["--into", "brain"]):
        r = runner.invoke(app, ["import", "notes", src, *args])
        assert r.exit_code == 1 and "--again" in r.output


def test_cli_refuses_an_unsafe_zip_cleanly(env, tmp_path):
    z = tmp_path / "bad.zip"
    z.write_bytes(make_zip({"../x.md": "x"}))
    r = runner.invoke(app, ["import", "notes", str(z)])
    assert r.exit_code == 1 and "unsafe path" in r.output


# -- web ----------------------------------------------------------------------------------


@pytest.fixture
def client(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        yield c


def upload(client, data: bytes, name: str = "Field notes.zip"):
    return client.post(
        "/api/imports/upload",
        params={"name": name},
        content=data,
        headers={"Content-Type": "application/zip"},
    )


def test_web_upload_plan_import_and_ingest(env, client):
    set_secret(env.home, "ANTHROPIC_API_KEY", SECRET)
    data = make_zip(
        {
            "a.md": "# A\n",
            "b.md": "# B\n",
            "keys.md": f"key {SECRET}\n",
        }
    )
    r = upload(client, data)
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert plan["name"] == "Field notes" and plan["notes"] == 2
    assert [s["path"] for s in plan["skipped"]] == ["keys.md"]
    up = r.json()["upload"]
    assert (env.home / "uploads" / f"{up}.zip").stat().st_mode & 0o077 == 0
    assert client.get("/api/imports").json()["imports"] == []

    r = client.post("/api/imports", json={"upload": up})
    assert r.status_code == 200, r.text
    assert r.json()["batch"] == "field-notes"
    assert not (env.home / "uploads" / f"{up}.zip").exists()
    assert client.post("/api/imports", json={"upload": up}).status_code == 404
    listed = client.get("/api/imports").json()["imports"]
    assert listed[0]["pending"] == 2 and listed[0]["next"][0].endswith("/a.md")

    # a note whose turn stops at a question waits, the next note goes ahead,
    # and the first is marked done once the answer finishes its turn
    env.model.script.extend(
        [
            call("ask_user", {"questions": ["Who is A?"]}, "q1"),
            AIMessage("B ingested"),
            AIMessage("A ingested"),
        ]
    )
    r = client.post("/api/imports/next", json={})
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["note"].endswith("/a.md") and first["interrupt"] is not None
    row = client.get("/api/imports").json()["imports"][0]
    assert (row["done"], row["waiting"]) == (0, 1)
    assert row["next"][0].endswith("/b.md")
    r = client.post("/api/imports/next", json={"batch": "field-notes"})
    assert r.json()["reply"] == "B ingested" and r.json()["note"].endswith("/b.md")
    r = client.post("/api/imports/next", json={})
    assert r.status_code == 409 and "waiting for your answer" in r.json()["detail"]
    done = client.post(
        f"/api/approvals/{first['thread_id']}",
        json={"value": {"answers": ["a colleague"]}},
    )
    assert done.status_code == 200 and done.json()["reply"] == "A ingested"
    row = client.get("/api/imports").json()["imports"][0]
    assert (row["done"], row["pending"], row["waiting"]) == (2, 0, 0)
    r = client.post("/api/imports/next", json={})
    assert r.status_code == 409 and "every imported note" in r.json()["detail"]


def test_web_repeat_needs_a_choice(env, client):
    first = upload(client, make_zip({"a.md": "a", "b.md": "b"})).json()
    assert first["repeats"] == []
    assert client.post("/api/imports", json={"upload": first["upload"]}).json()[
        "mode"
    ] == ("new")
    r = upload(client, make_zip({"a.md": "a2", "c.md": "c"})).json()
    [rep] = r["repeats"]
    assert rep["batch"] == "field-notes" and rep["replace"]["removed_sample"] == [
        "b.md"
    ]
    body = {"upload": r["upload"]}
    # without a choice: refused, and the upload is kept for the answer
    res = client.post("/api/imports", json=body)
    assert res.status_code == 409 and "merge, duplicate or replace" in res.text
    assert client.post("/api/imports", json=body | {"mode": "x"}).status_code == 422
    res = client.post(
        "/api/imports", json=body | {"mode": "replace", "into": "field-notes"}
    )
    assert res.status_code == 200 and res.json()["counts"]["removed"] == 1
    assert len(client.get("/api/imports").json()["imports"]) == 1


def test_web_bad_uploads(env, client):
    r = upload(client, make_zip({"../x.md": "x"}))
    assert r.status_code == 422 and "unsafe path" in r.json()["detail"]
    assert list((env.home / "uploads").iterdir()) == []
    r = upload(client, b"not a zip")
    assert r.status_code == 422
    assert client.post("/api/imports", json={"upload": "../../x"}).status_code == 422
    assert client.delete("/api/imports/upload/zz").status_code == 400
    r = upload(client, make_zip({"a.md": "x"}))
    up = r.json()["upload"]
    assert client.delete(f"/api/imports/upload/{up}").json() == {"discarded": True}
    assert client.post("/api/imports", json={"upload": up}).status_code == 404


def test_web_upload_too_large(env, client, monkeypatch):
    monkeypatch.setattr(importer, "MAX_TOTAL_BYTES", 100)
    r = upload(client, make_zip({"a.md": "x" * 500}))
    assert r.status_code == 413
    assert list((env.home / "uploads").iterdir()) == []


def test_web_needs_token(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        assert c.get("/api/imports").status_code == 401
        assert upload(c, b"x").status_code == 401
