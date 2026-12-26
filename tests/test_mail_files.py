"""Attachments from captured mails (F-041): offline, no model, no mail server."""

from __future__ import annotations

import base64
import contextlib
import json
import subprocess

import pytest
from test_mail_capture import ME, NOW, SOURCE, mail, reply, todos
from test_mcp_agents import fathom_env as base_env  # noqa: F401

from fathom.core import capture_review as cr
from fathom.core import mail_capture as mc
from fathom.core import mail_files as mf
from fathom.core.vault import Vault

CSV = b"item,cost\nkelp,120\n"
FILES = """    has_attachments: has_files
    attachments:
      tool: list_files
      args: {message: "{id}"}
      items: files
      id: id
      name: name
      size: size
      inline: isInline
      download: "mail/{id}/file/{attachment}"
"""
DOWNLOADS = """downloads:
  - {server: mail, tool: get_bytes, arg: path, content: data}
"""


def _config(base_env, extra: str = "") -> None:  # noqa: F811
    cfg = base_env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text()
        + f"mail_capture:\n  enabled: true\n  safe_senders: [{ME}]\n"
        + SOURCE
        + FILES
        + "  attachments: true\n  attachment_max_mb: 1\n"
        + extra
        + DOWNLOADS
    )


@pytest.fixture
def env(base_env):  # noqa: F811
    _config(base_env)
    return base_env


class FakeHub:
    def __init__(self, files=None, fail_download=False):
        self.calls: list[tuple[str, str, dict]] = []
        self.files = files if files is not None else [
            {"id": "a1", "name": "quote.csv", "size": len(CSV), "isInline": False},
            {"id": "a2", "name": "logo.png", "size": 10, "isInline": True},
            {"id": "a3", "name": "setup.exe", "size": 10, "isInline": False},
            {"id": "a4", "name": "big.xlsx", "size": 5 * 1024 * 1024, "isInline": False},
        ]
        self.fail_download = fail_download

    def call_full(self, server, tool, args, max_chars=0):
        self.calls.append((server, tool, args))
        if tool == "list_files":
            return json.dumps({"files": self.files})
        if tool == "get_bytes":
            if self.fail_download:
                return "Error: mail: throttled"
            return json.dumps({"data": base64.b64encode(CSV).decode()})
        raise AssertionError(tool)


def _use(monkeypatch, hub):
    monkeypatch.setattr(mc, "_open_hub", lambda home, cfg: contextlib.nullcontext(hub))


def with_files(mid, subject, flag=True):
    m = mail(mid, subject)
    m["has_files"] = flag
    return m


def test_the_files_of_a_captured_mail_are_kept_and_linked(env, monkeypatch):
    hub = FakeHub()
    _use(monkeypatch, hub)
    r = mc.run_check(
        env.home, now=NOW, reply=reply(with_files("m1", "[fathom] Review the quote"))
    )
    [o] = r.outcomes
    assert o.status == "captured"
    assert "1 file kept" in o.detail
    assert "setup.exe not kept: exe file type is not allowed" in o.detail
    assert "big.xlsx not kept: larger than 1 MB" in o.detail
    assert "logo.png" not in o.detail  # a picture in the body is not a file
    assert hub.calls[0] == ("mail", "list_files", {"message": "m1"})
    assert hub.calls[1] == (
        "mail",
        "get_bytes",
        {"path": "mail/m1/file/a1"},
    )
    assert len(hub.calls) == 2
    [t] = [a for a in todos(env) if "Review the quote" in a.text]
    assert "📎 [[2026-12-18-quote]]" in t.text
    vault = env.vault
    assert (vault / "raw/files/2026-12-18-quote.csv").read_bytes() == CSV
    page = (vault / "wiki/sources/2026-12-18-quote.md").read_text()
    assert "via: email" in page and "kelp" in page
    log = subprocess.run(
        ["git", "-C", str(vault), "log", "--format=%s", "-3"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert "fathom: attached quote.csv (email)" in log


def test_a_file_is_linked_to_the_initiative_the_capture_names(env, monkeypatch):
    p = env.vault / "wiki/initiatives/kelp.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("---\ntype: initiative\ntitle: Kelp\n---\n# Kelp\n", encoding="utf-8")
    Vault(env.vault).commit("kelp")
    _use(monkeypatch, FakeHub(files=[{"id": "a1", "name": "quote.csv", "size": 20}]))
    mc.run_check(
        env.home,
        now=NOW,
        reply=reply(with_files("m1", "[fathom] note: quote for the initiative Kelp")),
    )
    page = (env.vault / "wiki/sources/2026-12-18-quote.md").read_text()
    assert "[[kelp]]" in page.split("---")[1]


def test_off_by_default_and_no_files_means_no_call(base_env, monkeypatch):  # noqa: F811
    cfg = base_env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text()
        + f"mail_capture:\n  enabled: true\n  safe_senders: [{ME}]\n"
        + SOURCE
        + FILES
    )
    monkeypatch.setattr(mc, "_open_hub", lambda *a: pytest.fail("no files wanted"))
    r = mc.run_check(base_env.home, now=NOW, reply=reply(with_files("m1", "[fathom] x")))
    assert r.captured == 1


def test_a_mail_without_files_lists_nothing(env, monkeypatch):
    monkeypatch.setattr(mc, "_open_hub", lambda *a: pytest.fail("no files to list"))
    r = mc.run_check(
        env.home, now=NOW, reply=reply(with_files("m1", "[fathom] plain", flag=False))
    )
    assert r.captured == 1 and "file" not in r.outcomes[0].detail


def test_a_failed_download_still_captures(env, monkeypatch):
    _use(monkeypatch, FakeHub(fail_download=True))
    r = mc.run_check(env.home, now=NOW, reply=reply(with_files("m1", "[fathom] Still filed")))
    [o] = r.outcomes
    assert o.status == "captured"
    assert "quote.csv not kept: mail: throttled" in o.detail
    [t] = [a for a in todos(env) if "Still filed" in a.text]
    assert "📎" not in t.text
    assert not (env.vault / "raw/files").exists()


def test_a_blocked_listing_tool_is_not_called(env, monkeypatch):
    (env.home / "mcp_tools.json").write_text(
        json.dumps(
            {"servers": {"mail": {"tools": {"list_files": {"permission": "deny"}}}}}
        )
    )
    monkeypatch.setattr(mc, "_open_hub", lambda *a: pytest.fail("blocked"))
    r = mc.run_check(env.home, now=NOW, reply=reply(with_files("m1", "[fathom] x")))
    assert "set to Block" in r.outcomes[0].detail and r.captured == 1


def test_dummy_mailbox_files_wait_for_review(base_env, monkeypatch):  # noqa: F811
    from fathom.core import dummy

    _config(base_env, "  review: true\n")
    monkeypatch.setattr(dummy, "enabled", lambda: True)
    monkeypatch.setattr(mc, "_open_hub", lambda *a: pytest.fail("the dummy mailbox has the bytes"))
    mc.send_dummy(base_env.home, "[fathom] Check the quote", ME, files=[("quote.csv", CSV)])
    mc.send_dummy(base_env.home, "[fathom] Not this one", ME, files=[("x.csv", CSV)])
    r = mc.run_check(base_env.home, now=NOW)
    assert r.queued == 2 and "1 file held" in r.outcomes[0].detail
    first, second = cr.items(base_env.home)
    assert first.files == ["quote.csv"]
    held = base_env.home / mf.PENDING_DIR / first.id
    assert held.is_dir() and not (base_env.vault / "raw/files").exists()
    vault = Vault(base_env.vault)
    done = cr.answer(base_env.home, vault, first.id, True)
    assert done.status == "accepted" and "1 file kept" in done.result
    assert not held.exists()
    assert (base_env.vault / "raw/files/2026-12-18-quote.csv").read_bytes() == CSV
    [t] = [a for a in todos(base_env) if "Check the quote" in a.text]
    assert "📎 [[2026-12-18-quote]]" in t.text
    cr.answer(base_env.home, vault, second.id, False)
    assert not (base_env.home / mf.PENDING_DIR / second.id).exists()
    assert not (base_env.vault / "raw/files/2026-12-18-x.csv").exists()
    with pytest.raises(mc.MailCaptureError, match="small files"):
        mc.send_dummy(base_env.home, "[fathom] big", ME, files=[("b.csv", b"x" * (3 << 20))])


def test_choose_and_links():
    files = [mf.MailFile(str(i), f"f{i}.pdf", 10) for i in range(7)]
    keep, notes = mf.choose(files, ["pdf"], 100)
    assert len(keep) == mf.MAX_FILES and notes[0] == "f5.pdf not kept: at most 5 files a mail"
    assert mf.choose([mf.MailFile("1", "noext", 1)], ["pdf"], 100)[1] == [
        "noext not kept: no file type is not allowed"
    ]
    assert mf.with_links("x" * 3000, ["a"]).endswith(" 📎 [[a]]")
    assert len(mf.with_links("x" * 3000, ["a"])) <= 2000
    with pytest.raises(ValueError):
        mf.held("/tmp", "../etc")
