"""The review queue for captures from email (F-039)."""

from __future__ import annotations

import json
import stat
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from test_mail_capture import (
    AUTH,
    ME,
    NOW,
    SOURCE,
    TOKEN,
    add_mail_server,
    mail,
    reply,
    todos,
)
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app as cli_app
from fathom.core import capture_review as cr
from fathom.core import mail_capture as mc
from fathom.core.quick_capture import inbox_notes
from fathom.core.vault import Vault


def _config(base_env, review: bool) -> None:  # noqa: F811
    cfg = base_env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text()
        + f"mail_capture:\n  enabled: true\n  safe_senders: [{ME}]\n"
        + SOURCE
        + (f"  review: {'true' if review else 'false'}\n")
    )


@pytest.fixture
def env(base_env):  # noqa: F811
    _config(base_env, True)
    add_mail_server(base_env)
    return base_env


def test_off_by_default_files_straight_in(base_env):  # noqa: F811
    _config(base_env, False)
    r = mc.run_check(
        base_env.home, now=NOW, reply=reply(mail("a", "[fathom] buy milk"))
    )
    assert (r.captured, r.queued) == (1, 0)
    assert cr.items(base_env.home) == []


def test_review_on_queues_and_files_nothing(env):
    r = mc.run_check(
        env.home,
        now=NOW,
        reply=reply(
            mail("a", "[fathom] Ask Ana about the budget @Ana tomorrow"),
            mail("b", "[fathom idea] a guild for the data people"),
            mail("c", "[fathom] wire money", sender="someone@else.example"),
        ),
    )
    assert (r.captured, r.queued, r.skipped, r.failed) == (0, 2, 1, 0)
    assert r.to_json()["queued"] == 2
    assert not any("budget" in a.text for a in todos(env))
    assert not inbox_notes(Vault(env.vault))
    waiting = cr.items(env.home)
    assert [w.text for w in waiting] == [
        "Ask Ana about the budget @Ana tomorrow",
        "idea: a guild for the data people",
    ]
    assert waiting[0].sender == ME and waiting[0].id.startswith("c-")
    mode = stat.S_IMODE((env.home / cr.QUEUE_FILE).stat().st_mode)
    assert mode == 0o600
    # each mail once: the next check does not queue them again
    again = mc.run_check(
        env.home, now=NOW, reply=reply(mail("a", "[fathom] Ask Ana about the budget"))
    )
    assert again.queued == 0 and len(cr.items(env.home)) == 2


def test_dry_run_queues_nothing(env):
    r = mc.run_check(
        env.home, now=NOW, reply=reply(mail("a", "[fathom] buy milk")), dry_run=True
    )
    assert r.queued == 1 and "would wait for review" in r.outcomes[0].detail
    assert cr.items(env.home) == []


def test_accept_files_it_dated_from_when_the_mail_arrived(env):
    sent = (NOW - timedelta(days=1)).isoformat()
    mc.run_check(
        env.home,
        now=NOW,
        reply=reply(
            mail("a", "[fathom] Ask Ana about the budget @Ana tomorrow", received=sent)
        ),
    )
    [w] = cr.items(env.home)
    vault = Vault(env.vault)
    p = cr.preview(vault, w)
    assert p["kind"] == "todo" and p["due"] == NOW.date().isoformat()
    done = cr.answer(env.home, vault, w.id, True)
    assert done.status == "accepted" and done.result.startswith("to-do:")
    [t] = [a for a in todos(env) if "Ask Ana about the budget" in a.text]
    assert t.due == NOW.date()
    assert cr.items(env.home) == []
    assert cr.items(env.home, None)[0].status == "accepted"
    with pytest.raises(ValueError, match="already accepted"):
        cr.answer(env.home, vault, w.id, False)


def test_accept_with_an_edit_and_reject(env):
    mc.run_check(
        env.home,
        now=NOW,
        reply=reply(mail("a", "[fathom] buy milk"), mail("b", "[fathom] wire money")),
    )
    first, second = cr.items(env.home)
    vault = Vault(env.vault)
    with pytest.raises(cr.ReviewError, match="empty"):
        cr.answer(env.home, vault, first.id, True, "   ")
    done = cr.answer(env.home, vault, first.id, True, "note: buy oat milk")
    assert done.edited and done.result == "note: buy oat milk"
    assert any("buy oat milk" in n for n in inbox_notes(vault))
    gone = cr.answer(env.home, vault, second.id, False)
    assert gone.status == "rejected"
    assert not any("wire money" in a.text for a in todos(env))
    with pytest.raises(KeyError):
        cr.answer(env.home, vault, "c-nothere", True)


def test_a_log_capture_previews_and_files_as_worklog(env):
    mc.run_check(
        env.home,
        now=NOW,
        reply=reply(mail("a", "[fathom log] Reviewed the rollout for 45m")),
    )
    [w] = cr.items(env.home)
    vault = Vault(env.vault)
    assert cr.preview(vault, w)["kind"] == "log"
    assert cr.answer(env.home, vault, w.id, True).result.startswith("worklog:")


def test_a_busy_vault_leaves_it_waiting(env, monkeypatch):
    from fathom.core.worklog import VaultBusy

    mc.run_check(env.home, now=NOW, reply=reply(mail("a", "[fathom] buy milk")))
    [w] = cr.items(env.home)

    def busy(*a, **k):
        raise VaultBusy("Fathom is busy")

    monkeypatch.setattr(cr, "add_capture", busy)
    with pytest.raises(VaultBusy):
        cr.answer(env.home, Vault(env.vault), w.id, True)
    assert cr.items(env.home)[0].status == "pending"


def test_a_full_queue_leaves_the_mail_for_the_next_check(env, monkeypatch):
    monkeypatch.setattr(cr, "MAX_WAITING", 1)
    r = mc.run_check(
        env.home,
        now=NOW,
        reply=reply(mail("a", "[fathom] one"), mail("b", "[fathom] two")),
    )
    assert (r.queued, r.failed) == (1, 1)
    assert "already wait for review" in r.outcomes[1].detail
    monkeypatch.setattr(cr, "MAX_WAITING", 5)
    r = mc.run_check(env.home, now=NOW, reply=reply(mail("b", "[fathom] two")))
    assert r.queued == 1  # the failed one was tried again


def test_answered_ones_are_forgotten_after_a_month_waiting_ones_never(env):
    mc.run_check(
        env.home,
        now=NOW,
        reply=reply(mail("a", "[fathom] one"), mail("b", "[fathom] two")),
    )
    first, _ = cr.items(env.home)
    cr.answer(env.home, Vault(env.vault), first.id, False)
    path = env.home / cr.QUEUE_FILE
    data = json.loads(path.read_text())
    old = (datetime.now(UTC) - timedelta(days=90)).isoformat()
    for d in data:
        d["created"] = old
        if d["status"] != "pending":
            d["decided"] = old
    path.write_text(json.dumps(data))
    assert [i.text for i in cr.items(env.home, None)] == ["two"]


def test_a_broken_queue_file_is_never_written_over(env):
    path = env.home / cr.QUEUE_FILE
    path.write_text("{not json")
    with pytest.raises(cr.QueueUnreadable):
        cr.items(env.home)
    assert cr.count(env.home) is None
    r = mc.run_check(env.home, now=NOW, reply=reply(mail("a", "[fathom] buy milk")))
    assert r.failed == 1 and "QueueUnreadable" in r.outcomes[0].detail
    assert path.read_text() == "{not json"  # the owner's notes are still there
    path.unlink()  # fixed: the mail is tried again
    r = mc.run_check(env.home, now=NOW, reply=reply(mail("a", "[fathom] buy milk")))
    assert r.queued == 1


def test_unknown_keys_are_ignored(env):
    mc.run_check(env.home, now=NOW, reply=reply(mail("a", "[fathom] buy milk")))
    path = env.home / cr.QUEUE_FILE
    data = json.loads(path.read_text())
    data[0]["from_a_newer_version"] = 1
    path.write_text(json.dumps(data))
    assert [i.text for i in cr.items(env.home)] == ["buy milk"]


def test_an_accept_that_cannot_be_filed_keeps_waiting(env):
    mc.run_check(env.home, now=NOW, reply=reply(mail("a", "[fathom] buy milk")))
    [w] = cr.items(env.home)
    vault = Vault(env.vault)
    with pytest.raises(cr.ReviewError, match="still waits"):
        cr.answer(env.home, vault, w.id, True, "log:")
    [again] = cr.items(env.home)
    assert again.status == "pending" and again.text == "log:" and again.edited
    assert cr.answer(env.home, vault, w.id, True, "buy oat milk").status == "accepted"


def test_a_queue_write_error_fails_only_that_mail(env, monkeypatch):
    real = cr.enqueue
    calls = []

    def flaky(home, text, *a, **kw):
        calls.append(text)
        if text == "two":
            raise OSError("disk full")
        return real(home, text, *a, **kw)

    monkeypatch.setattr(cr, "enqueue", flaky)
    r = mc.run_check(
        env.home,
        now=NOW,
        reply=reply(mail("a", "[fathom] one"), mail("b", "[fathom] two")),
    )
    assert (r.queued, r.failed) == (1, 1)
    monkeypatch.setattr(cr, "enqueue", real)
    r = mc.run_check(
        env.home,
        now=NOW,
        reply=reply(mail("a", "[fathom] one"), mail("b", "[fathom] two")),
    )
    assert r.queued == 1  # only the failed one again
    assert [i.text for i in cr.items(env.home)] == ["one", "two"]


def test_cli_review(env, monkeypatch):
    monkeypatch.setattr(
        mc,
        "fetch",
        lambda *a: reply(mail("a", "[fathom] ping Ravi"), mail("b", "[fathom] nope")),
    )
    r = CliRunner().invoke(cli_app, ["capture-mail"])
    assert r.exit_code == 0, r.output
    assert "2 waiting for review" in r.stdout and "capture-mail review" in r.stdout
    r = CliRunner().invoke(cli_app, ["capture-mail", "review"])
    assert r.exit_code == 0, r.output
    first, second = cr.items(env.home)
    assert first.id in r.stdout and "to-do: ping Ravi" in r.stdout
    r = CliRunner().invoke(
        cli_app,
        ["capture-mail", "review", "--accept", first.id, "--text", "ping Ravi again"],
    )
    assert r.exit_code == 0, r.output
    assert "accepted" in r.stdout
    r = CliRunner().invoke(cli_app, ["capture-mail", "review", "--reject", second.id])
    assert r.exit_code == 0 and "rejected" in r.stdout
    r = CliRunner().invoke(cli_app, ["capture-mail", "review"])
    assert "No captures wait" in r.stdout
    r = CliRunner().invoke(cli_app, ["capture-mail", "review", "--text", "x"])
    assert r.exit_code != 0 and "--text goes with --accept" in r.output
    r = CliRunner().invoke(cli_app, ["capture-mail", "review", "--accept", "c-zz"])
    assert r.exit_code != 0 and "no capture waits" in r.output
    assert any("ping Ravi again" in a.text for a in todos(env))


def test_web_review(env, monkeypatch):
    from fathom.web.app import create_app

    monkeypatch.setattr(
        mc,
        "fetch",
        lambda *a: reply(
            mail("w", "[fathom] water the plants @Ana"), mail("x", "[fathom] spam")
        ),
    )
    with TestClient(create_app(env.home, TOKEN)) as c:
        g = c.get("/api/mail-capture", headers=AUTH).json()
        assert g["review"] is True and g["waiting"] == 0
        r = c.post("/api/capture/mail", headers=AUTH).json()
        assert r["queued"] == 2 and r["captured"] == 0
        assert c.get("/api/mail-capture", headers=AUTH).json()["waiting"] == 2
        pending = c.get("/api/capture/review", headers=AUTH).json()["pending"]
        assert [p["preview"]["kind"] for p in pending] == ["todo", "todo"]
        assert pending[0]["preview"]["owner"] == "Ana"
        bad = c.post(
            f"/api/capture/review/{pending[0]['id']}",
            headers=AUTH,
            json={"decision": "accept", "text": "  "},
        )
        assert bad.status_code == 422
        ok = c.post(
            f"/api/capture/review/{pending[0]['id']}",
            headers=AUTH,
            json={"decision": "accept", "text": "water the ferns @Ana"},
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["status"] == "accepted" and ok.json()["edited"]
        again = c.post(
            f"/api/capture/review/{pending[0]['id']}",
            headers=AUTH,
            json={"decision": "reject"},
        )
        assert again.status_code == 409
        rej = c.post(
            f"/api/capture/review/{pending[1]['id']}",
            headers=AUTH,
            json={"decision": "reject"},
        )
        assert rej.json()["status"] == "rejected"
        assert (
            c.post(
                "/api/capture/review/c-none", headers=AUTH, json={"decision": "reject"}
            ).status_code
            == 404
        )
        # the setting is off: filed straight in again
        r = c.put("/api/settings/mail-capture", headers=AUTH, json={"review": False})
        assert r.status_code == 200 and r.json()["review"] is False
        monkeypatch.setattr(
            mc, "fetch", lambda *a: reply(mail("y", "[fathom] feed the cat"))
        )
        assert c.post("/api/capture/mail", headers=AUTH).json()["captured"] == 1
    texts = [a.text for a in todos(env)]
    assert any("water the ferns" in t for t in texts)
    assert not any("spam" in t for t in texts)
    assert any("feed the cat" in t for t in texts)


def test_a_mailed_decision_waits_and_is_logged_on_accept(env):
    mc.run_check(
        env.home,
        now=NOW,
        reply=reply(mail("d", "[fathom decision] Atlas moves to eu-west")),
    )
    [w] = cr.items(env.home)
    vault = Vault(env.vault)
    assert cr.preview(vault, w) == {"kind": "decision", "text": "Atlas moves to eu-west"}
    done = cr.answer(env.home, vault, w.id, True)
    assert done.result == "decision: Atlas moves to eu-west"
    log = (env.vault / "wiki" / "decisions.md").read_text(encoding="utf-8")
    assert "Atlas moves to eu-west" in log
