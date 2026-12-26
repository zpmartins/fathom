"""Publish a status page (F-049): offline, no model, no server."""

from __future__ import annotations

import contextlib
import json
import subprocess
from datetime import date

import pytest
from fastapi.testclient import TestClient
from test_mail_capture import AUTH, TOKEN
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app as cli_app
from fathom.core import status_publish as cp
from fathom.core.vault import Vault
from fathom.web.app import create_app

PAGE = """---
type: initiative
title: Kelp
status: red
status_reason: Spend is rising, see [[cirrus-q4]]
status_date: 2026-12-15
trend: down
goal: Cut cloud spend 20%
milestones:
  - {name: Cirrus renewal signed, date: 2027-01-06}
---
# Kelp

## Status

Red: bill up 12% ([[cirrus-q4|the Q4 invoice]]).

## Facts

- A private fact [[x]] 📅 2026-12-09 ^c-kp30

## Scope

<!-- scope:start -->
- [ ] Iceberg compaction job 👤 [[Priya Raman]] 📅 2026-12-18 — [[kelp#^a-kp03]]
- [ ] Review the quote 📎 [[2026-12-19-quote]] 📅 2026-12-25 — [[inbox#^a-fsjt]]
<!-- scope:end -->

## Working notes

Keep this to myself.
"""

PUBLISH = """publish:
  source:
    server: docs
    space: "98765"
    create: {tool: create_page, args: {parent: "{space}", name: "{title}", text: "{body}"}, id: page.id}
    update: {tool: update_page, args: {page_id: "{page}", name: "{title}", text: "{body}"}}
"""


@pytest.fixture
def env(base_env, monkeypatch):  # noqa: F811
    from fathom.core import dummy

    monkeypatch.setattr(dummy, "enabled", lambda: True)
    p = base_env.vault / "wiki/initiatives/kelp.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(PAGE, encoding="utf-8")
    Vault(base_env.vault).commit("kelp")
    return base_env


def test_the_report_leaves_private_parts_out(env):
    r = cp.build(Vault(env.vault), "kelp", "SPACE", date(2026, 12, 19))
    assert r.title == "Kelp: status"
    assert r.body.startswith(
        "# Kelp: status\n\n**Status:** Red (as of 2026-12-15), trend down. Spend is rising, see cirrus-q4\n"
    )
    assert "**Goal:** Cut cloud spend 20%" in r.body
    assert "| Cirrus renewal signed | 2027-01-06 |" in r.body
    assert "Red: bill up 12% (the Q4 invoice)." in r.body
    assert "- [ ] Iceberg compaction job 👤 Priya Raman 📅 2026-12-18\n" in r.body
    assert "- [ ] Review the quote 📅 2026-12-25" in r.body
    for gone in ("private fact", "Keep this to myself", "<!--", "^a-", "[[", "📎"):
        assert gone not in r.body
    assert r.body.endswith("_Published from Fathom on 2026-12-19._\n")
    assert r.target() == "creates a page in SPACE"
    with pytest.raises(cp.PublishError, match="no page"):
        cp.build(Vault(env.vault), "nope")


def test_publish_creates_then_updates(env):
    report, spec = cp.preview(env.home, "kelp")
    assert spec["server"] == cp.DUMMY_SERVER and report.space == "DUMMY"
    out = cp.publish(env.home, "kelp", report.body)
    assert out["created"] and out["result"].startswith("created page ")
    pid = out["publish_page"]
    text = (env.vault / "wiki/initiatives/kelp.md").read_text()
    assert f'publish_page: "{pid}"' in text
    log = subprocess.run(["git", "-C", str(env.vault), "log", "--format=%s", "-1"], capture_output=True, text=True, check=True).stdout
    assert log.strip() == f"fathom: kelp published to page {pid}"
    report2, _ = cp.preview(env.home, "kelp")
    assert report2.target() == f"updates page {pid}"
    again = cp.publish(env.home, "kelp", report2.body)
    assert again == {"page": "wiki/initiatives/kelp.md", "publish_page": pid, "created": False, "result": f"updated page {pid}"}
    data = json.loads((env.home / cp.DUMMY_FILE).read_text())
    assert list(data) == [pid] and data[pid]["title"] == "Kelp: status"


def test_nothing_is_sent_when_the_page_changed_since_the_preview(env):
    with pytest.raises(cp.PublishError, match="changed since the preview"):
        cp.publish(env.home, "kelp", "an older text")
    assert not (env.home / cp.DUMMY_FILE).exists()


def test_the_chosen_tools_are_called(base_env, monkeypatch):  # noqa: F811
    p = base_env.vault / "wiki/initiatives/kelp.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(PAGE, encoding="utf-8")
    Vault(base_env.vault).commit("kelp")
    cfg = base_env.home / "config.yaml"
    cfg.write_text(cfg.read_text() + PUBLISH)
    calls = []

    class Hub:
        def call_full(self, server, tool, args, max_chars=0):
            calls.append((tool, args))
            return json.dumps({"page": {"id": "4242"}})

    monkeypatch.setattr("fathom.core.doctor.open_hub", lambda *a: contextlib.nullcontext(Hub()))
    report, _ = cp.preview(base_env.home, "kelp")
    out = cp.publish(base_env.home, "kelp", report.body)
    assert out["publish_page"] == "4242"
    tool, args = calls[0]
    assert tool == "create_page"
    assert args == {"parent": "98765", "name": "Kelp: status", "text": report.body}
    report, _ = cp.preview(base_env.home, "kelp")
    cp.publish(base_env.home, "kelp", report.body)
    assert calls[1][0] == "update_page" and calls[1][1]["page_id"] == "4242"
    (base_env.home / "mcp_tools.json").write_text(
        json.dumps({"servers": {"docs": {"tools": {"update_page": {"permission": "deny"}}}}})
    )
    with pytest.raises(cp.PublishError, match="Block"):
        cp.publish(base_env.home, "kelp", report.body)


def test_no_connection_says_how(base_env):  # noqa: F811
    p = base_env.vault / "wiki/initiatives/kelp.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(PAGE, encoding="utf-8")
    with pytest.raises(cp.PublishError, match="Status pages"):
        cp.publish(base_env.home, "kelp")


def test_cli_and_web(env):
    r = CliRunner().invoke(cli_app, ["publish-status", "kelp"])
    assert r.exit_code == 0, r.output
    assert "# Kelp: status" in r.output and "creates a page in DUMMY" in r.output
    assert not (env.home / cp.DUMMY_FILE).exists()
    with TestClient(create_app(env.home, TOKEN)) as c:
        pre = c.get("/api/publish/preview", params={"page": "wiki/initiatives/kelp.md"}, headers=AUTH).json()
        assert pre["available"] and pre["ready"] and pre["title"] == "Kelp: status"
        stale = c.post("/api/publish", headers=AUTH, json={"page": pre["page"], "body": "old"})
        assert stale.status_code == 409
        done = c.post("/api/publish", headers=AUTH, json={"page": pre["page"], "body": pre["body"]}).json()
        assert done["created"] is True
        assert c.get("/api/publish/preview", params={"page": "../../etc/passwd"}, headers=AUTH).status_code == 404


@pytest.mark.parametrize(
    ("page_id", "ok"),
    [("team/space:12", True), ("https://wiki.example/p/7?v=1", True), ('a"b', False), ("a b", False), ("", False)],
)
def test_any_tools_page_id_is_remembered_or_refused(env, monkeypatch, page_id, ok):
    """An id that is dropped silently would publish a second page next time."""
    class Hub:
        def call_full(self, *a, **k):
            return json.dumps({"id": page_id})

    monkeypatch.setattr("fathom.core.doctor.open_hub", lambda *a: contextlib.nullcontext(Hub()))
    monkeypatch.setattr(
        cp, "source", lambda home, cfg=None: {"server": "w", "space": "S", "create": {"tool": "c"}, "update": {"tool": "u"}}
    )
    if not ok:
        with pytest.raises(cp.PublishError, match="usable id"):
            cp.publish(env.home, "kelp")
        return
    cp.publish(env.home, "kelp")
    assert cp.preview(env.home, "kelp")[0].publish_page == page_id
