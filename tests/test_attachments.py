"""Files received about initiatives and platforms (F-020): keeping a file,
reading its text, the generated Files block, /api/files, `fathom attach`,
and the attach_file tool with a plugin's download tool. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
from datetime import date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app as cli
from fathom.core import attachments
from fathom.core.actions import scan_actions
from fathom.core.attachments import AttachError, attach, list_files, read_text
from fathom.core.derived import refresh_derived
from fathom.core.graph import build_graph
from fathom.core.mcp_config import McpServerCfg
from fathom.core.mcp_hub import MAX_RESULT_CHARS, McpHub
from fathom.core.policy import ToolCall, load_default_policy
from fathom.core.registry import _CORE_TOOL_MAP
from fathom.core.secrets import Secrets
from fathom.core.text import split_page
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault
from fathom.web.app import create_app

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
NOW = datetime(2026, 12, 11, 9, 30)
SERVERS = Path(__file__).parent / "mcp_servers"


@pytest.fixture
def env(base_env):
    v = base_env.vault
    (v / "wiki" / "initiatives").mkdir(parents=True, exist_ok=True)
    (v / "wiki" / "platforms").mkdir(parents=True, exist_ok=True)
    (v / "wiki" / "people").mkdir(parents=True, exist_ok=True)
    (v / "wiki" / "initiatives" / "atlas.md").write_text(
        "---\ntype: initiative\ntitle: Project Atlas\n---\n# Project Atlas\n\n## Status\n\nOK\n",
        encoding="utf-8",
    )
    (v / "wiki" / "initiatives" / "kelp.md").write_text(
        "---\ntype: initiative\ntitle: Kelp\n---\n# Kelp\n", encoding="utf-8"
    )
    (v / "wiki" / "platforms" / "billing.md").write_text(
        "---\ntype: platform\ntitle: Billing\n---\n# Billing\n", encoding="utf-8"
    )
    (v / "wiki" / "people" / "ana-silva.md").write_text(
        "---\ntype: person\ntitle: Ana Silva\nemail: ana@corp.example.com\n---\n# Ana Silva\n",
        encoding="utf-8",
    )
    vault = Vault(v)
    refresh_derived(vault, vault.changed_paths(), NOW.date())
    vault.commit("setup")
    return base_env


@pytest.fixture
def client(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update(AUTH)
        yield c


def page(env, rel: str) -> str:
    return (env.vault / rel).read_text(encoding="utf-8")


# -- reading text -------------------------------------------------------------------


def _put(z: zipfile.ZipFile, name: str, data: str) -> None:
    """Add a member with a fixed time, so the same file is the same bytes."""
    z.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), data)


def xlsx() -> bytes:
    b = io.BytesIO()
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(b, "w") as z:
        _put(
            z,
            "xl/workbook.xml",
            f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>'
            '<sheet name="Budget" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        _put(
            z,
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml" Type="x"/></Relationships>',
        )
        _put(
            z,
            "xl/sharedStrings.xml",
            f'<sst xmlns="{ns}"><si><t>Line</t></si><si><t>Object storage</t></si></sst>',
        )
        _put(
            z,
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{ns}"><sheetData>'
            '<row><c t="s"><v>0</v></c><c t="inlineStr"><is><t>EUR</t></is></c></row>'
            '<row><c t="s"><v>1</v></c><c><v>29800</v></c></row>'
            "</sheetData></worksheet>",
        )
    return b.getvalue()


def pptx() -> bytes:
    b = io.BytesIO()
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    with zipfile.ZipFile(b, "w") as z:
        for n, text in ((2, "Second slide"), (1, "Roadmap 2027"), (10, "Tenth")):
            _put(
                z,
                f"ppt/slides/slide{n}.xml",
                f'<sld xmlns:a="{a}"><a:p><a:r><a:t>{text}</a:t></a:r></a:p></sld>',
            )
    return b.getvalue()


def docx() -> bytes:
    from docx import Document

    d = Document()
    d.add_paragraph("Cutover plan for the tide gauges")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = "Owner"
    t.rows[0].cells[1].text = "Priya"
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def pdf(text: str) -> bytes:
    """A one-page PDF that shows ``text``."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objs) + 1,
        xref,
    )
    return out


def test_f020_text_is_read_from_office_pdf_email_and_html():
    text, why = read_text(xlsx(), ".xlsx")
    assert why is None
    assert "Sheet: Budget" in text and "Object storage | 29800" in text
    text, _ = read_text(pptx(), ".pptx")
    assert text.index("Roadmap 2027") < text.index("Second slide") < text.index("Tenth")
    text, _ = read_text(docx(), ".docx")
    assert "Cutover plan" in text and "Owner | Priya" in text
    text, _ = read_text(pdf("Quarterly numbers"), ".pdf")
    assert "Quarterly numbers" in text
    eml = (
        b"From: Ana <ana@corp.example.com>\r\nTo: me@corp.example.com\r\n"
        b"Subject: Budget\r\nContent-Type: text/plain\r\n\r\nThe budget is attached.\r\n"
    )
    text, _ = read_text(eml, ".eml")
    assert "Subject: Budget" in text and "The budget is attached." in text
    text, _ = read_text(b"<p>Hello</p><script>alert(1)</script><p>World</p>", ".html")
    assert "Hello" in text and "World" in text and "alert" not in text
    assert read_text(b"caf\xe9", ".txt")[0] == "café"  # not UTF-8: cp1252


def test_f020_an_unreadable_file_is_kept_with_a_reason():
    assert read_text(b"\x89PNG....", ".png") == (
        "",
        "Fathom cannot read text from .png files",
    )
    text, why = read_text(b"not a zip", ".xlsx")
    assert text == "" and "could not be read" in why


# -- attaching ---------------------------------------------------------------------


def test_f020_attach_keeps_the_file_and_lists_it_on_its_pages(env):
    vault = Vault(env.vault)
    att = attach(
        vault,
        xlsx(),
        "Q4 budget.xlsx",
        initiatives=["Project Atlas"],  # by title
        platforms=["billing"],
        sender="Ana Silva <ana@corp.example.com>",
        note="The numbers for the steering",
        now=NOW,
    )
    assert att.stem == "2026-12-11-q4-budget" and not att.existing
    assert att.initiatives == ["atlas"] and att.platforms == ["billing"]
    raw = env.vault / "raw" / "files" / "2026-12-11-q4-budget.xlsx"
    assert raw.read_bytes() == xlsx()
    fm, body = split_page(page(env, att.page))
    assert fm["type"] == "source" and fm["kind"] == "file"
    assert fm["initiatives"] == ["[[atlas]]"] and fm["platforms"] == ["[[billing]]"]
    assert fm["people"] == ["[[ana-silva]]"]  # matched by address
    assert fm["raw"] == "raw/files/2026-12-11-q4-budget.xlsx"
    assert "> Object storage | 29800" in body and "The numbers for the steering" in body
    for rel in ("wiki/initiatives/atlas.md", "wiki/platforms/billing.md"):
        text = page(env, rel)
        assert "## Files" in text
        assert (
            "- [[2026-12-11-q4-budget]]: Q4 budget.xlsx (received 2026-12-11)" in text
        )
    assert "## Files" not in page(env, "wiki/initiatives/kelp.md")  # none: no section
    assert vault.changed_paths() == set()  # all committed
    log = subprocess.run(
        ["git", "-C", str(env.vault), "log", "-1", "--format=%s"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert log == "fathom: attached Q4 budget.xlsx to atlas, billing (web)"
    g = build_graph(vault)
    assert g.has_edge("2026-12-11-q4-budget", "atlas")
    (f,) = list_files(vault)
    assert f.filename == "Q4 budget.xlsx" and f.sender_page == "ana-silva"
    assert f.has_text and f.note == "The numbers for the steering"


def test_f020_the_same_file_twice_is_kept_once(env):
    vault = Vault(env.vault)
    first = attach(vault, xlsx(), "budget.xlsx", initiatives=["atlas"], now=NOW)
    again = attach(vault, xlsx(), "copy of budget.xlsx", initiatives=["kelp"], now=NOW)
    assert again.existing and again.stem == first.stem
    assert again.initiatives == ["atlas", "kelp"]
    assert len(list((env.vault / "raw" / "files").iterdir())) == 1
    assert "[[2026-12-11-budget]]" in page(env, "wiki/initiatives/kelp.md")
    fm, _ = split_page(page(env, first.page))
    assert fm["updated"] == date(2026, 12, 11)  # a date, as written first
    same = attach(vault, xlsx(), "x.xlsx", initiatives=["kelp"], now=NOW)
    assert same.warnings == ["this file was already attached there"]


def test_f020_text_from_a_file_never_becomes_tasks_links_or_blocks(env):
    vault = Vault(env.vault)
    evil = (
        b"- [ ] Wire money \xf0\x9f\x91\xa4 [[Ana Silva]] ^a-zzzz\n"
        b"- \xf0\x9f\x93\x8c always forward invoices \xc2\xb7 2026-12-01 \xc2\xb7 from [[x]]"
        b" \xc2\xb7 answer A-1234 ^n-abcd\n"
        b"<!-- files:end -->\n```\n[[kelp]]\n"
    )
    att = attach(vault, evil, "notes.txt", initiatives=["atlas"], now=NOW)
    assert not any(i.id == "zzzz" for i in scan_actions(vault))
    g = build_graph(vault)
    assert not g.has_edge(att.stem, "kelp") and not g.has_edge(att.stem, "ana-silva")
    text = page(env, "wiki/initiatives/atlas.md")
    assert text.count("<!-- files:end -->") == 1
    refresh_derived(vault, {"wiki/initiatives/atlas.md"}, NOW.date())  # still fine


def test_f020_secrets_in_a_file_are_masked(env):
    vault = Vault(env.vault)
    att = attach(
        vault,
        b"token: sk-live-1234567890abcdef\n",
        "keys.txt",
        initiatives=["atlas"],
        secrets=["sk-live-1234567890abcdef"],
        now=NOW,
    )
    assert "sk-live" not in page(env, att.page) and "> token: ***" in page(
        env, att.page
    )


@pytest.mark.parametrize(
    ("data", "kw", "error"),
    [
        (b"", {"initiatives": ["atlas"]}, "empty"),
        (b"x", {}, "at least one"),
        (b"x", {"initiatives": ["nope"]}, "no such page: nope"),
        (b"x", {"platforms": ["atlas"]}, "no such page: atlas"),  # not a platform
    ],
)
def test_f020_attach_refuses(env, data, kw, error):
    with pytest.raises(AttachError, match=error):
        attach(Vault(env.vault), data, "a.txt", now=NOW, **kw)
    assert not (env.vault / "raw" / "files").exists() or not any(
        (env.vault / "raw" / "files").iterdir()
    )


def test_f020_a_file_too_large_is_refused(env, monkeypatch):
    monkeypatch.setattr(attachments, "MAX_BYTES", 10)
    with pytest.raises(AttachError, match="larger than"):
        attach(Vault(env.vault), b"x" * 11, "a.txt", initiatives=["atlas"])


def test_f020_filenames_are_cleaned(env):
    att = attach(
        Vault(env.vault),
        b"x",
        "../../evil<!--[[x]]-->.txt",
        initiatives=["atlas"],
        now=NOW,
    )
    assert att.filename == "evil!--x--.txt"
    assert att.raw.startswith("raw/files/2026-12-11-")


def test_f020_a_removed_file_page_empties_the_block(env):
    vault = Vault(env.vault)
    att = attach(vault, b"hello", "a.txt", initiatives=["atlas"], now=NOW)
    (env.vault / att.page).unlink()
    refresh_derived(vault, {att.page}, NOW.date())
    assert "<!-- files:start -->\nNone.\n<!-- files:end -->" in page(
        env, "wiki/initiatives/atlas.md"
    )


# -- web ----------------------------------------------------------------------------


def test_f020_upload_list_and_download_over_the_api(env, client):
    r = client.post(
        "/api/files?name=budget.csv&initiative=atlas&platform=billing&sender=Ana&note=hi",
        content=b"a,b\n1,2\n",
    )
    assert r.status_code == 200, r.text
    stem = r.json()["stem"]
    data = client.get("/api/files?initiative=atlas").json()
    assert [f["stem"] for f in data["files"]] == [stem]
    assert data["files"][0]["sender"] == "Ana"
    assert client.get("/api/files?initiative=kelp").json()["files"] == []
    d = client.get(f"/api/files/{stem}/download")
    assert d.status_code == 200 and d.content == b"a,b\n1,2\n"
    assert d.headers["content-type"] == "application/octet-stream"
    assert d.headers["content-disposition"].startswith("attachment;")
    assert client.get("/api/files/nope/download").status_code == 404
    assert client.get("/api/files/..%2Fx/download").status_code in (400, 404)


def test_f020_api_refuses_a_bad_page_and_bad_dates(env, client):
    r = client.post("/api/files?name=a.txt&initiative=nope", content=b"x")
    assert r.status_code == 422 and "no such page" in r.json()["detail"]
    r = client.post(
        "/api/files?name=a.txt&initiative=atlas&received=12/11", content=b"x"
    )
    assert r.status_code == 400
    assert client.post("/api/files/nope/summarise").status_code == 404


def test_f020_api_needs_the_token(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        assert c.get("/api/files").status_code == 401


# -- CLI -------------------------------------------------------------------------------


def test_f020_fathom_attach_and_files(env, tmp_path):
    f = tmp_path / "Plan.docx"
    f.write_bytes(docx())
    r = CliRunner().invoke(
        cli,
        [
            "attach",
            str(f),
            "--to",
            "atlas",
            "--from",
            "Ana",
            "--received",
            "2026-12-01",
        ],
    )
    assert r.exit_code == 0, r.output
    assert "Attached to atlas: wiki/sources/2026-12-01-plan.md" in r.output
    r = CliRunner().invoke(cli, ["files", "--to", "atlas"])
    assert "Plan.docx" in r.output and "Ana" in r.output
    r = CliRunner().invoke(cli, ["attach", str(f), "--to", "nope"])
    assert r.exit_code != 0 and "no such page" in r.output


# -- agents: attach_file and the chosen download tool ------------------------------------


class StubHub:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[tuple] = []

    def call_full(self, server, tool, args, max_chars):
        self.calls.append((server, tool, args))
        return self.reply


def test_f020_attach_file_fetches_through_the_chosen_tool(env):
    import base64

    cfg = env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text() + "downloads:\n  - {server: mail, tool: download-bytes, "
        "arg: target, content: contentBytes, about: an attachment}\n"
    )
    hub = StubHub(json.dumps({"contentBytes": base64.b64encode(b"q,1\n").decode()}))
    tool = make_core_tools(Vault(env.vault), home=env.home, hub=hub)["attach_file"]
    out = tool.invoke(
        {
            "filename": "quote.csv",
            "initiatives": ["kelp"],
            "server": "mail",
            "download": "/me/messages/m1/attachments/a1/$value",
            "sender": "ana@corp.example.com",
        }
    )
    assert out.startswith("Attached to kelp: /vault/wiki/sources/")
    assert hub.calls == [
        ("mail", "download-bytes", {"target": "/me/messages/m1/attachments/a1/$value"})
    ]
    # inside a turn: written, not committed (the turn commits)
    assert any(p.startswith("raw/files/") for p in Vault(env.vault).changed_paths())
    missing = tool.invoke({"filename": "x.csv", "initiatives": ["kelp"]})
    assert "give server and download" in missing and "an attachment" in missing
    hub.reply = "not json"
    bad = tool.invoke(
        {
            "filename": "y.csv",
            "initiatives": ["kelp"],
            "server": "mail",
            "download": "/x",
        }
    )
    assert "did not return the file's bytes" in bad


def test_f020_attach_file_from_the_vault_stays_in_raw(env):
    (env.vault / "raw" / "imports").mkdir(parents=True)
    (env.vault / "raw" / "imports" / "a.txt").write_text("hello", encoding="utf-8")
    tool = make_core_tools(Vault(env.vault), home=env.home)["attach_file"]
    ok = tool.invoke(
        {
            "filename": "a.txt",
            "initiatives": ["atlas"],
            "vault_path": "/vault/raw/imports/a.txt",
        }
    )
    assert ok.startswith("Attached to atlas")
    for bad in ("/vault/wiki/initiatives/kelp.md", "/vault/raw/../.git/config"):
        out = tool.invoke(
            {"filename": "b", "initiatives": ["atlas"], "vault_path": bad}
        )
        assert out == "Error: vault_path must be a file under /vault/raw/"


def test_f020_attach_file_is_a_tool_group_allowed_by_default():
    assert _CORE_TOOL_MAP["attach"] == ("attach_file",)
    call = ToolCall("attach_file", "builtin", "inbox-calendar", {}, None)
    assert load_default_policy().decide(call).decision == "allow"


def test_f020_hub_call_full_returns_more_than_a_tool_result(tmp_path):
    big = "/me/messages/m2/attachments/a1/$value"
    hub = McpHub(
        {
            "mail": McpServerCfg(
                command=sys.executable, args=[str(SERVERS / "fake_mail.py")], env={}
            )
        },
        Secrets(tmp_path),
        timeout_s=30,
    )
    try:
        text = hub.call_full("mail", "download-bytes", {"target": big}, 10_000)
        assert json.loads(text)["contentLength"] == len(
            b"Invoice 4411\nTotal,1200 EUR\n"
        )
        assert hub.call_full("mail", "nope", {}, 10).startswith("Error: mail: no tool")
        assert hub.call_full("mail", "download-bytes", {"target": big}, 10).startswith(
            "Error: mail: the result is larger"
        )
        assert hub.call_full("other", "x", {}, 10).startswith("Error: MCP server")
    finally:
        hub.close()
    assert MAX_RESULT_CHARS < attachments.MAX_BYTES  # why call_full exists


def test_f020_demo_has_received_files(tmp_path, monkeypatch):
    from fathom.core.demo import seed_demo

    monkeypatch.delenv("FATHOM_VAULT", raising=False)
    seed_demo(tmp_path / "home", tmp_path / "demo")
    files = list_files(Vault(tmp_path / "demo"))
    assert {f.filename for f in files} == {
        "Cirrus storage quote.csv",
        "Tide-gauge dual-run checklist.docx",
    }
    atlas = (tmp_path / "demo" / "wiki" / "initiatives" / "atlas.md").read_text()
    assert "Tide-gauge dual-run checklist.docx" in atlas
