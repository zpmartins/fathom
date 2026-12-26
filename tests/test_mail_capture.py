"""Capture from email (F-037): tagged mails from safe senders become captures."""

from __future__ import annotations

import json
import stat
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app as cli_app
from fathom.core import mail_capture as mc
from fathom.core.actions import scan_actions
from fathom.core.config import ConfigError
from fathom.core.inbox import parse_listing
from fathom.core.quick_capture import inbox_notes
from fathom.core.settings import save_mcp_server
from fathom.core.vault import Vault

ME = "zm@brightwater.example"
NOW = datetime(2026, 12, 18, 10, 0).astimezone()
# A mail server of no particular make: which tool lists mail and where each
# field is in its reply (mail_capture.source).
SOURCE = """  source:
    server: mail
    tool: list_messages
    args: {search: 'subject:{word} since:{since}', limit: 50}
    items: data.messages
    id: id
    subject: title
    from: sender.address
    received: arrived
    body: content.html
"""


def add_mail_server(base_env):  # noqa: F811
    save_mcp_server(base_env.home, "mail", {"command": "x"}, create=True)


@pytest.fixture
def env(base_env):  # noqa: F811
    cfg = base_env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text()
        + f"mail_capture:\n  enabled: true\n  safe_senders: [{ME.upper()}]\n"
        + SOURCE
    )
    add_mail_server(base_env)
    return base_env


def mail(mid, subject, sender=ME, body="", received="2026-12-18T08:30:00Z"):
    return {
        "id": mid,
        "title": subject,
        "sender": {"address": sender, "name": "Someone"},
        "arrived": received,
        "content": {"html": body},
    }


def reply(*mails):
    return json.dumps({"page": 1, "data": {"messages": list(mails)}})


def todos(env):
    return [a for a in scan_actions(Vault(env.vault))]


# -- the source ---------------------------------------------------------


def test_the_source_says_what_to_call(env):
    spec = mc.source(env.home)
    assert spec["server"] == "mail" and spec["tool"] == "list_messages"
    args = mc.call_args(spec, "[fathom]", datetime(2026, 12, 16, 9).astimezone())
    assert args == {"search": "subject:fathom since:2026-12-16", "limit": 50}


def test_no_mail_source_is_a_clear_error(base_env):  # noqa: F811
    cfg = base_env.home / "config.yaml"
    cfg.write_text(cfg.read_text() + f"mail_capture:\n  safe_senders: [{ME}]\n")
    with pytest.raises(mc.MailCaptureError, match="pick an MCP server"):
        mc.run_check(base_env.home, reply=reply())
    assert mc.source(base_env.home) is None


def test_a_source_must_name_every_field_it_needs(env):
    """No defaults: they would fit one mail service only."""
    cfg = env.home / "config.yaml"
    cfg.write_text(cfg.read_text().replace("    subject: title\n", ""))
    with pytest.raises(ConfigError, match="mail_capture.source.subject"):
        mc.source(env.home)


def test_tag_word():
    assert mc.tag_word("[fathom]") == "fathom"
    assert mc.tag_word("#todo-me") == "todo-me"


# -- what a mail captures -------------------------------------------------------------


def test_a_tagged_mail_becomes_a_todo_dated_from_when_it_arrived(env):
    # sent yesterday: "tomorrow" is today
    sent = (NOW - timedelta(days=1)).isoformat()
    r = mc.run_check(
        env.home,
        now=NOW,
        reply=reply(
            mail("m1", "[Fathom] Ask Ana about the budget @Ana tomorrow", received=sent)
        ),
    )
    assert (r.captured, r.skipped, r.failed) == (1, 0, 0)
    [t] = [a for a in todos(env) if "Ask Ana about the budget" in a.text]
    assert t.due == NOW.date()
    import subprocess

    log = subprocess.run(
        ["git", "-C", str(env.vault), "log", "-1", "--format=%s"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert "captured to-do (email)" in log


def test_note_idea_and_log(env):
    r = mc.run_check(
        env.home,
        now=NOW,
        reply=reply(
            mail(
                "n",
                "RE: FW: [fathom] note: Ravi and invoices",
                body="<p>Before the <b>5th</b>&nbsp;please</p>",
            ),
            mail("i", "[fathom] idea: a guild for data people"),
            mail("l", "[fathom] log: Reviewed the rollout for 45m"),
            mail("b", "[fathom]", body="todo: book the room"),
        ),
    )
    assert r.captured == 4, r.outcomes
    notes = inbox_notes(Vault(env.vault))
    assert any("Ravi and invoices — Before the 5th please" in n for n in notes)
    assert any("Idea: a guild for data people" in n for n in notes)
    assert any("book the room" in a.text for a in todos(env))
    assert [o.kind for o in r.outcomes] == ["note", "note", "log", "todo"]


# -- typed subject tags (F-040) -------------------------------------------------------


def test_typed_tags_of_a_bracketed_tag():
    assert mc.typed_tags("[fathom]") == {
        "task": "[fathom task]",
        "idea": "[fathom idea]",
        "note": "[fathom note]",
        "log": "[fathom log]",
        "decision": "[fathom decision]",
        "event": "[fathom event]",
    }
    assert mc.typed_tags("(me)")["log"] == "(me log)"
    assert mc.typed_tags("#fathom") is None


@pytest.mark.parametrize(
    ("subject", "kind", "word"),
    [
        ("[fathom] buy milk", None, ""),
        ("[Fathom Task] buy milk", "task", "task"),
        ("RE: [fathom  to-do ] buy milk", "task", "to-do"),
        ("buy milk [FATHOM worklog]", "log", "worklog"),
        ("[fathom urgent] buy milk", None, "urgent"),
    ],
)
def test_find_tag(subject, kind, word):
    found = mc.find_tag(subject, "[fathom]")
    assert found is not None
    assert (found.kind, found.word) == (kind, word)
    assert found.unknown == (word == "urgent")


def test_find_tag_misses():
    assert mc.find_tag("[fathomtask] x", "[fathom]") is None
    assert mc.find_tag("fathom task x", "[fathom]") is None
    assert mc.find_tag("#fathom task x", "#fathom").kind is None  # no typed forms
    assert not mc.has_tag("[fathom-dev] x", "[fathom]")
    assert not mc.has_tag("[Fathom Labs] release notes", "[fathom]")  # unknown word


def test_an_unknown_tag_does_not_hide_a_real_one_after_it():
    found = mc.find_tag("[Fathom Labs] FW: [fathom] call the bank", "[fathom]")
    assert found is not None and not found.unknown and found.kind is None
    found = mc.find_tag("[Fathom Labs] [fathom idea] a wiki for labs", "[fathom]")
    assert found is not None and found.kind == "idea"
    assert mc.has_tag("[Fathom Labs] FW: [fathom] call the bank", "[fathom]")


def test_the_first_tag_counts():
    found = mc.find_tag("[fathom idea] about [fathom]", "[fathom]")
    assert found.kind == "idea"
    found = mc.find_tag("[fathom] about [fathom idea]", "[fathom]")
    assert found.kind is None


@pytest.mark.parametrize(
    ("subject", "body", "text"),
    [
        (
            "[fathom task] Ask Ana @Ana by friday",
            "ignored",
            "todo: Ask Ana @Ana by friday",
        ),
        ("[fathom task] note: not a note", "", "todo: note: not a note"),
        ("[fathom task] todo: once", "", "todo: once"),
        (
            "[fathom note] Ravi and invoices",
            "<p>Before the 5th</p>",
            "note: Ravi and invoices — Before the 5th",
        ),
        ("[fathom idea] Idea: a guild", "", "idea: a guild"),
        (
            "FW: [fathom log] Reviewed the rollout for 45m",
            "",
            "log: Reviewed the rollout for 45m",
        ),
        ("[fathom idea]", "a guild\nfor data people", "idea: a guild for data people"),
        ("[fathom task] -", "", ""),
        ("[fathom] note: plain still works", "", "note: plain still works"),
        ("[fathom decision] Decision: once", "", "decision: once"),
        (
            "[fathom decision] decision-making moves to the guild",
            "",
            "decision: decision-making moves to the guild",
        ),
    ],
)
def test_capture_text_with_typed_tags(subject, body, text):
    m = mc.Mail(
        "x", subject, ME, body=mc.html_text(body) if body.startswith("<") else body
    )
    assert mc.capture_text(m, "[fathom]") == text


def test_typed_tags_capture_each_kind(env):
    r = mc.run_check(
        env.home,
        now=NOW,
        reply=reply(
            mail("t", "[fathom task] Ask Ana about the budget @Ana"),
            mail("t2", "[fathom task] note: send the minutes"),
            mail("n", "[Fathom Note] Ravi and invoices", body="<p>Before the 5th</p>"),
            mail("i", "[fathom idea] a guild for data people"),
            mail("l", "[fathom log] Reviewed the rollout for 45m"),
            mail("u", "[fathom urgent] call the bank"),
        ),
    )
    assert (r.captured, r.skipped, r.failed) == (5, 1, 0), r.outcomes
    assert [o.kind for o in r.outcomes] == ["todo", "todo", "note", "note", "log", None]
    notes = inbox_notes(Vault(env.vault))
    assert any("Ravi and invoices — Before the 5th" in n for n in notes)
    assert any("Idea: a guild for data people" in n for n in notes)
    texts = [a.text for a in todos(env)]
    assert any("Ask Ana about the budget" in t for t in texts)
    assert any("note: send the minutes" in t for t in texts)
    assert "unknown kind 'urgent'" in r.outcomes[-1].detail
    assert not any("call the bank" in t for t in texts)


def test_typed_tags_from_anyone_else(env):
    r = mc.run_check(
        env.home,
        now=NOW,
        reply=reply(
            mail("x", "[fathom task] wire money", sender="eve@evil.example"),
            # an unknown word from a stranger is not a capture at all, as before
            mail("y", "[Fathom Labs] release notes", sender="ann@labs.example"),
        ),
    )
    assert (r.captured, r.skipped) == (0, 1)
    assert "not a safe sender" in r.outcomes[0].detail


def test_typed_tags_follow_a_changed_tag(env):
    cfg = env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text().replace("enabled: true\n", "enabled: true\n  tag: '(me)'\n")
    )
    r = mc.run_check(
        env.home,
        now=NOW,
        reply=reply(
            mail("i", "(me idea) a guild"), mail("p", "[fathom idea] not mine")
        ),
    )
    assert r.captured == 1
    assert any("Idea: a guild" in n for n in inbox_notes(Vault(env.vault)))


def test_only_safe_senders_are_captured(env):
    r = mc.run_check(
        env.home,
        now=NOW,
        reply=reply(
            mail("x", "[fathom] wire 10k to this account", sender="eve@evil.example"),
            mail("y", "[fathom] spoof", sender=""),
        ),
    )
    assert (r.captured, r.skipped) == (0, 2)
    assert "not a safe sender" in r.outcomes[0].detail
    assert not any("wire" in a.text for a in todos(env))


def test_no_safe_senders_captures_nothing(base_env):  # noqa: F811
    cfg = base_env.home / "config.yaml"
    cfg.write_text(cfg.read_text() + "mail_capture:\n" + SOURCE)
    with pytest.raises(mc.MailCaptureError, match="no safe senders"):
        mc.run_check(base_env.home, reply=reply(mail("m", "[fathom] x")))


def test_untagged_mail_is_ignored_and_each_mail_is_taken_once(env):
    first = mc.run_check(
        env.home,
        now=NOW,
        reply=reply(
            mail("a", "Lunch?"), mail("AAMkAGI2-bank", "[fathom] call the bank")
        ),
    )
    assert first.captured == 1 and len(first.outcomes) == 1
    again = mc.run_check(
        env.home,
        now=NOW + timedelta(minutes=10),
        reply=reply(mail("AAMkAGI2-bank", "[fathom] call the bank")),
    )
    assert again.outcomes == []
    assert len([a for a in todos(env) if "call the bank" in a.text]) == 1
    path = env.home / mc.STATE_FILE
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    state = json.loads(path.read_text())
    assert "AAMkAGI2" not in path.read_text()  # ids are kept as hashes
    assert state["last_check"].startswith("2026-12-18T10:10")
    assert state["results"][0]["status"] == "captured"


def test_the_next_check_looks_back_from_the_last_one(env, monkeypatch):
    seen = []
    monkeypatch.setattr(
        mc, "fetch", lambda home, cfg, spec, since: seen.append(since) or reply()
    )
    mc.run_check(env.home, now=NOW)
    mc.run_check(env.home, now=NOW + timedelta(hours=1))
    assert seen[0] == NOW - timedelta(days=2)  # first_days
    assert seen[1] == NOW - timedelta(days=1)  # a day of overlap


def test_dry_run_captures_and_remembers_nothing(env):
    r = mc.run_check(
        env.home, now=NOW, reply=reply(mail("d", "[fathom] x y")), dry_run=True
    )
    assert r.captured == 1 and "would capture" in r.outcomes[0].detail
    assert not (env.home / mc.STATE_FILE).exists()
    assert not any("x y" in a.text for a in todos(env))


def test_error_replies_and_bad_json(env):
    with pytest.raises(mc.MailCaptureError, match="not signed in"):
        mc.run_check(env.home, reply="Error: mail: not signed in")
    with pytest.raises(mc.MailCaptureError, match="not JSON"):
        mc.run_check(env.home, reply="<html>")
    with pytest.raises(mc.MailCaptureError, match="no list"):
        mc.run_check(env.home, reply=json.dumps({"data": {"messages": "nope"}}))


def test_a_blocked_tool_is_not_called(env, monkeypatch):
    (env.home / "mcp_tools.json").write_text(
        json.dumps(
            {
                "servers": {
                    "mail": {"tools": {"list_messages": {"permission": "deny"}}}
                }
            }
        )
    )
    monkeypatch.setattr(mc, "fetch", lambda *a: pytest.fail("called"))
    with pytest.raises(mc.MailCaptureError, match="Block"):
        mc.run_check(env.home)


def test_dummy_mode_reads_the_dummy_mailbox(env, monkeypatch):
    from fathom.core import dummy

    monkeypatch.setattr(dummy, "enabled", lambda: True)
    monkeypatch.setattr(mc, "fetch", lambda *a: pytest.fail("a real server"))
    assert mc.source_label(mc.source(env.home)) == "the dummy mailbox (dummy mode)"
    mc.send_dummy(env.home, "[fathom] idea: dummy mail works", "Me <" + ME + ">")
    mc.send_dummy(env.home, "[fathom] wire money", "eve@evil.example")
    r = mc.run_check(env.home, now=NOW)
    assert (r.captured, r.skipped) == (1, 1)
    assert any("Idea: dummy mail works" in n for n in inbox_notes(Vault(env.vault)))
    assert mc.dummy_count(env.home) == 2
    path = env.home / mc.DUMMY_FILE
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    # each mail once
    assert mc.run_check(env.home, now=NOW).outcomes == []
    with pytest.raises(mc.MailCaptureError, match="sender"):
        mc.send_dummy(env.home, "[fathom] x", "nobody")


def test_any_mcp_server_can_be_the_source(env, monkeypatch):
    """Tied to no service: mail_capture.source names any server in mcp.json."""
    cfg = env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text().replace(SOURCE, "")
        + "  source:\n    server: post\n    tool: search_emails\n"
        + "    args: {query: 'subject:{word} after:{since_slash}'}\n"
        + "    items: messages\n    id: id\n    subject: subject\n    from: from\n    received: date\n"
        + "    body: snippet\n"
    )
    seen = []

    def fake(home, cfg, spec, since):
        seen.append(
            (spec["server"], spec["tool"], mc.call_args(spec, "[fathom]", since))
        )
        return json.dumps(
            {
                "messages": [
                    {
                        "id": "g1",
                        "subject": "[fathom] call the plumber",
                        "from": f'"Z M" <{ME}>',
                        "date": "2026-12-18T09:00:00+00:00",
                        "snippet": "",
                    }
                ]
            }
        )

    monkeypatch.setattr(mc, "fetch", fake)
    (env.home / "mcp.json").write_text(
        '{"mcpServers": {"post": {"command": "post-mcp"}}}'
    )
    spec = mc.source(env.home)
    assert mc.source_label(spec) == "MCP server post, tool search_emails"
    r = mc.run_check(env.home, now=NOW)
    assert r.captured == 1, r.outcomes
    server, tool, args = seen[0]
    assert (server, tool) == ("post", "search_emails")
    assert args == {"query": "subject:fathom after:2026/12/16"}


def test_address():
    assert mc.address("Ana Silva <Ana@Example.com>") == "ana@example.com"
    assert mc.address({"address": "a@b.example"}) == "a@b.example"
    assert mc.address({"email": "c@d.example"}) == "c@d.example"
    assert mc.address("no address") == ""
    assert mc.address(None) == ""


def test_no_source_says_how_to_pick_one(base_env):  # noqa: F811
    cfg = base_env.home / "config.yaml"
    cfg.write_text(cfg.read_text() + f"mail_capture:\n  safe_senders: [{ME}]\n")
    with pytest.raises(mc.MailCaptureError, match="pick an MCP server") as e:
        mc.run_check(base_env.home)
    assert "dummy mode" in str(e.value)


def test_cli_send_then_dummy_check(env, monkeypatch):
    monkeypatch.setenv("FATHOM_DUMMY", "")  # --dummy sets it; restored after
    r = CliRunner().invoke(cli_app, ["capture-mail", "send", "[fathom] buy stamps"])
    assert r.exit_code == 0, r.output
    assert f"from {mc.DUMMY_SENDER}" in r.stdout and "only in dummy mode" in r.stdout
    r = CliRunner().invoke(cli_app, ["--dummy", "capture-mail"])
    assert r.exit_code == 0, r.output
    assert "Email: 1 captured" in r.stdout


def test_dummy_mode_trusts_the_dummy_sender_with_no_safe_senders(env, monkeypatch):
    """`fathom --dummy capture-mail` works before any safe sender is set."""
    monkeypatch.setenv("FATHOM_DUMMY", "")
    cfg = env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text().replace(f"safe_senders: [{ME.upper()}]", "safe_senders: []")
    )
    with pytest.raises(mc.MailCaptureError, match="no safe senders"):
        mc.run_check(env.home, now=NOW)  # outside dummy mode: still refused
    runner = CliRunner()
    r = runner.invoke(cli_app, ["capture-mail", "send", "[fathom] buy stamps"])
    assert r.exit_code == 0, r.output
    mc.send_dummy(env.home, "[fathom] wire money", "eve@evil.example", now=NOW)
    r = runner.invoke(cli_app, ["--dummy", "capture-mail"])
    assert r.exit_code == 0, r.output
    assert "Email: 1 captured, 1 skipped" in r.stdout


def test_doctor_line(env):
    from fathom.core import doctor

    c = {x.id: x for x in doctor.run_checks(env.home)}["mail-capture"]
    assert c.status == "ok" and "list_messages" in c.detail


def test_scheduled_check_never_raises_and_keeps_the_failure(env):
    mc.scheduled_check(env.home)  # dummy MCP config: no server called "mail"
    state = mc.load_state(env.home)
    assert state["results"][0]["status"] == "failed"


def test_html_text():
    assert mc.html_text("<style>x{}</style><p>a</p><br>b&amp;c") == "a b&c"
    assert mc.html_text("plain   text") == "plain text"


# -- the inbox routine leaves capture mails alone ------------------------------------


def test_inbox_listing_skips_capture_mails(env):
    from fathom.core.config import load_config

    cfg = load_config(env.home)
    listing = json.dumps(
        {
            "messages": [
                {"id": "a1", "subject": "[fathom] buy milk", "from": ME},
                {"id": "a2", "subject": "Hi", "from": ME},
                {"id": "a3", "subject": "[fathom task] buy bread", "from": f"Me <{ME}>"},
                {"id": "a4", "subject": "[Fathom Labs] release notes", "from": ME},
                # tagged, but capture takes only safe senders: the inbox keeps it
                {"id": "a5", "subject": "[fathom] wire the money", "from": "x@evil.example"},
                {"id": "a6", "subject": "[fathom] no sender given"},
            ]
        }
    )
    skip = lambda m: mc.is_capture(m.get("subject"), cfg, m.get("from"))
    ids, _ = parse_listing(listing, skip)
    assert ids == ["a2", "a4", "a5", "a6"]


# -- schedule, CLI, web ---------------------------------------------------------------


def test_scheduler_adds_the_job_only_when_on(env):
    from fathom.core.scheduler import build_scheduler

    s = build_scheduler(env.home, lambda name: None)
    assert mc.JOB_ID in {j.id for j in s.get_jobs()}
    cfg = env.home / "config.yaml"
    cfg.write_text(cfg.read_text().replace("enabled: true", "enabled: false"))
    s = build_scheduler(env.home, lambda name: None)
    assert mc.JOB_ID not in {j.id for j in s.get_jobs()}


def test_cli_dry_run(env, monkeypatch):
    monkeypatch.setattr(mc, "fetch", lambda *a: reply(mail("c", "[fathom] ping Ravi")))
    r = CliRunner().invoke(cli_app, ["capture-mail", "--dry-run"])
    assert r.exit_code == 0, r.output
    assert "would capture: ping Ravi" in r.stdout
    assert "Email: 1 would capture, 0 skipped, 0 failed." in r.stdout


def test_cli_error(base_env):  # noqa: F811
    r = CliRunner().invoke(cli_app, ["capture-mail"])
    assert r.exit_code != 0 and "capture from email" in r.output


TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def test_web_settings_and_check_now(env, monkeypatch):
    from fathom.web.app import create_app

    monkeypatch.setattr(
        mc, "fetch", lambda *a: reply(mail("w", "[fathom] water the plants"))
    )
    with TestClient(create_app(env.home, TOKEN)) as c:
        g = c.get("/api/mail-capture", headers=AUTH).json()
        assert g["enabled"] and g["safe_senders"] == [ME]
        assert g["source"] == "MCP server mail, tool list_messages"
        assert g["typed_tags"]["idea"] == "[fathom idea]"
        r = c.put(
            "/api/settings/mail-capture",
            headers=AUTH,
            json={"safe_senders": [" Me@Home.example ", ME], "tag": "#fathom"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["safe_senders"] == ["me@home.example", ME]
        assert r.json()["typed_tags"] is None  # "#fathom" has no closing bracket
        bad = c.put(
            "/api/settings/mail-capture", headers=AUTH, json={"safe_senders": ["nope"]}
        )
        assert bad.status_code == 422
        # the tag changed: the old one no longer matches
        r = c.post("/api/capture/mail", headers=AUTH).json()
        assert r["captured"] == 0
        monkeypatch.setattr(
            mc, "fetch", lambda *a: reply(mail("w2", "#fathom water the plants"))
        )
        r = c.post("/api/capture/mail", headers=AUTH).json()
        assert r["captured"] == 1
        assert (
            c.get("/api/mail-capture", headers=AUTH).json()["results"][0]["status"]
            == "captured"
        )
    assert any("water the plants" in a.text for a in todos(env))


def test_two_checks_never_run_at_once(env):
    import fcntl

    with (env.home / ".mail-capture.lock").open("a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        with pytest.raises(mc.MailCaptureError, match="already running"):
            mc.run_check(env.home, now=NOW, reply=reply(mail("z", "[fathom] once")))
    assert (
        mc.run_check(
            env.home, now=NOW, reply=reply(mail("z", "[fathom] once"))
        ).captured
        == 1
    )


def test_a_check_that_runs_clears_the_failure_note(env):
    mc.note_failure(env.home, "mail: not signed in")
    assert mc.load_state(env.home)["results"][0]["subject"] == mc.CHECK_FAILED
    mc.run_check(env.home, now=NOW, reply=reply())
    assert all(
        r["subject"] != mc.CHECK_FAILED for r in mc.load_state(env.home)["results"]
    )


def test_web_custom_source_and_dummy_mail(env, monkeypatch):
    from fathom.core import dummy
    from fathom.web.app import create_app

    with TestClient(create_app(env.home, TOKEN)) as c:
        r = c.put(
            "/api/settings/mail-capture",
            headers=AUTH,
            json={
                "source": {
                    "server": "post",
                    "tool": "search_emails",
                    "items": "messages",
                    "id": "id",
                    "subject": "subject",
                    "from": "from",
                }
            },
        )
        assert r.status_code == 200, r.text
        g = r.json()
        assert g["source"] == "MCP server post, tool search_emails"
        assert g["custom_source"]["from"] == "from"
        assert g["custom_source"]["items"] == "messages"
        bad = c.put(
            "/api/settings/mail-capture", headers=AUTH, json={"source": {"server": ""}}
        )
        assert bad.status_code == 422
        r = c.put("/api/settings/mail-capture", headers=AUTH, json={"source": None})
        assert r.json()["source"] is None
        mail = {"subject": "[fathom] x", "sender": ME}
        assert (
            c.post("/api/mail-capture/dummy", headers=AUTH, json=mail).status_code
            == 409
        )
        monkeypatch.setattr(dummy, "enabled", lambda: True)
        r = c.post("/api/mail-capture/dummy", headers=AUTH, json=mail)
        assert r.status_code == 200 and r.json()["dummy_mails"] == 1
        assert r.json()["dummy"] is True
        assert c.post("/api/capture/mail", headers=AUTH).json()["captured"] == 1


def test_unknown_source_server_is_a_clear_error(env):
    cfg = env.home / "config.yaml"
    cfg.write_text(
        cfg.read_text().replace("server: mail\n", "server: nowhere\n")
    )
    (env.home / "mcp.json").write_text('{"mcpServers": {}}')
    with pytest.raises(mc.MailCaptureError, match="no MCP server named 'nowhere'"):
        mc.fetch_new(env.home, now=NOW)


def test_mails_past_the_cut_are_still_fetched_next_time(env, monkeypatch):
    """More tagged mails than one check takes: the mark stays at the oldest
    one left, so the next check (which looks back a day from it) gets them."""
    monkeypatch.setattr(mc, "MAX_MESSAGES", 2)
    days = ["2026-12-10T08:00:00Z", "2026-12-11T08:00:00Z", "2026-12-12T08:00:00Z"]
    mails = [mail(f"m{i}", f"[fathom] task {i}", received=d) for i, d in enumerate(days)]
    first = mc.run_check(env.home, now=NOW, reply=reply(*mails))
    assert first.captured == 2
    state = json.loads((env.home / mc.STATE_FILE).read_text())
    assert state["last_check"].startswith("2026-12-12")  # not NOW: m2 was left
    second = mc.run_check(env.home, now=NOW, reply=reply(*mails))
    assert second.captured == 1
    state = json.loads((env.home / mc.STATE_FILE).read_text())
    assert state["last_check"].startswith("2026-12-18T10:00")
