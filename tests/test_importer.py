"""Importing a notes archive (F-017): planning, copying, ingest state, CLI, web. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import io
import os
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
    # a second import of the same name gets its own folder
    again = run_import(home, vault, plan_import(src))
    assert again["batch"] == "team-notes-2"

    # ingest bookkeeping: the oldest import first, one fixed thread per note
    batch, note, tid = importer.claim_next(home, vault)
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
