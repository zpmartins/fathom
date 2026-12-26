"""Notices when a scheduled routine needs you (F-015), against a local server."""

# ruff: noqa: F811
from __future__ import annotations

import threading
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_inbox import fathom_env  # noqa: F401
from test_mcp_agents import call
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from test_scheduler import seed_old, write_routine
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import notify
from fathom.core.config import ConfigError, load_config
from fathom.core.routines import discover_routines, run_routine
from fathom.core.scheduler import scheduled_run
from fathom.core.secrets import set_secret

runner = CliRunner()


class Inbox:
    def __init__(self, status: int = 200, location: str | None = None) -> None:
        self.received: list[dict] = []
        self.status = status
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                n = int(self.headers.get("Content-Length", 0))
                outer.received.append(
                    {
                        "path": self.path,
                        "headers": dict(self.headers),
                        "body": self.rfile.read(n).decode("utf-8"),
                    }
                )
                self.send_response(outer.status)
                if location:
                    self.send_header("Location", location)
                self.end_headers()

            def log_message(self, *a) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/fathom-topic"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def inbox():
    box = Inbox()
    yield box
    box.close()


def set_notify(env, text: str) -> None:
    cfg = env.home / "config.yaml"
    cfg.write_text(cfg.read_text() + "notify:\n" + text, encoding="utf-8")


def test_no_notify_section_sends_nothing(fathom_env):
    assert load_config(fathom_env.home).notify.url is None
    sent = notify.send(fathom_env.home, "tidy", "waiting")
    assert not sent.ok and "no notify url" in sent.detail


def test_bad_url_is_a_config_error(fathom_env):
    set_notify(fathom_env, "  url: ftp://example.org/x\n")
    with pytest.raises(ConfigError, match="http"):
        load_config(fathom_env.home)


def test_unknown_outcome_rejected(fathom_env):
    set_notify(fathom_env, "  url: http://127.0.0.1:9/x\n  when: [sometimes]\n")
    with pytest.raises(ConfigError):
        load_config(fathom_env.home)


def test_waiting_routine_sends_one_notice(fathom_env, inbox):
    env = fathom_env
    set_notify(env, f"  url: {inbox.url}\n")
    seed_old(env)
    write_routine(env, "tidy", "Remove old pages.")
    env.model.script.append(
        call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1")
    )
    scheduled_run(env.home, "tidy")
    assert len(inbox.received) == 1
    got = inbox.received[0]
    assert got["path"] == "/fathom-topic"
    assert got["body"] == "Fathom: tidy is waiting for you (an approval or a question)."
    assert got["headers"]["Title"] == "Fathom"
    assert "Authorization" not in got["headers"]
    # The next scheduled run is skipped while it waits: no second notice.
    scheduled_run(env.home, "tidy")
    assert len(inbox.received) == 1
    assert (env.home / "notify-state.json").exists()


def test_error_notice_and_on_filter(fathom_env, inbox):
    env = fathom_env
    set_notify(env, f"  url: {inbox.url}\n  when: [error]\n")
    scheduled_run(env.home, "ghost")  # no routine file: an error
    assert [r["body"] for r in inbox.received] == [
        "Fathom: ghost failed. See routines.log or the Schedules tab."
    ]
    assert inbox.received[0]["headers"]["Tags"] == "warning"


def test_waiting_not_sent_when_not_listed(fathom_env, inbox):
    env = fathom_env
    set_notify(env, f"  url: {inbox.url}\n  when: [error]\n")
    seed_old(env)
    write_routine(env, "tidy", "Remove old pages.")
    yesterday = date.today() - timedelta(days=1)
    env.model.script.append(
        call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1")
    )
    with env.open() as s:
        run_routine(s, discover_routines(env.home)["tidy"], today=yesterday)
    scheduled_run(env.home, "tidy")
    assert inbox.received == []


def test_url_and_token_from_secrets_are_masked(fathom_env, inbox):
    env = fathom_env
    set_secret(env.home, "FATHOM_NOTIFY_URL", inbox.url)
    set_secret(env.home, "FATHOM_NOTIFY_TOKEN", "tok-0123456789abcdef")
    set_notify(env, "  url_env: FATHOM_NOTIFY_URL\n  auth_env: FATHOM_NOTIFY_TOKEN\n")
    # A routine named like a secret value must not leak it in the text.
    sent = notify.send(env.home, "tok-0123456789abcdef", "error")
    assert sent.ok
    got = inbox.received[0]
    assert got["headers"]["Authorization"] == "Bearer tok-0123456789abcdef"
    assert "tok-0123456789abcdef" not in got["body"]


def test_missing_secret_reported(fathom_env):
    set_notify(fathom_env, "  url_env: FATHOM_NOTIFY_URL\n")
    sent = notify.send(fathom_env.home, "tidy", "error")
    assert not sent.ok and "FATHOM_NOTIFY_URL is not set" in sent.detail


def test_send_never_raises(fathom_env):
    # Nothing listens on port 9 (discard): connection refused, not an exception.
    set_notify(fathom_env, "  url: http://127.0.0.1:9/x\n")
    sent = notify.send(fathom_env.home, "tidy", "error")
    assert not sent.ok


def test_http_error_reported(fathom_env):
    box = Inbox(status=403)
    try:
        set_notify(fathom_env, f"  url: {box.url}\n")
        sent = notify.send(fathom_env.home, "tidy", "error")
        assert (sent.ok, sent.detail) == (False, "HTTP 403")
    finally:
        box.close()


def test_cli_notify_test(fathom_env, inbox):
    res = runner.invoke(app, ["notify", "test"])
    assert res.exit_code == 1 and "no notify url" in res.output
    set_notify(fathom_env, f"  url: {inbox.url}\n")
    res = runner.invoke(app, ["notify", "test"])
    assert res.exit_code == 0, res.output
    assert "Test notice sent" in res.output
    assert inbox.received[0]["body"].startswith("Fathom: Test notice")


def test_notify_secrets_listed_in_settings(fathom_env):
    from fathom.core.redaction import secret_names
    from fathom.web.settings_api import secret_uses

    set_notify(fathom_env, "  url_env: FATHOM_NOTIFY_URL\n  auth_env: NTOK\n")
    assert {"FATHOM_NOTIFY_URL", "NTOK"} <= secret_names(fathom_env.home)
    uses = secret_uses(fathom_env.home)
    assert uses["NTOK"] == ["notifications"]


def test_redirect_is_not_delivery(fathom_env):
    box = Inbox(status=301, location="https://ntfy.sh/topic")
    try:
        set_notify(fathom_env, f"  url: {box.url}\n")
        sent = notify.send(fathom_env.home, "tidy", "error")
        assert not sent.ok
        assert "redirects to https://ntfy.sh/topic" in sent.detail
    finally:
        box.close()


def test_json_format(fathom_env, inbox):
    import json

    set_notify(fathom_env, f"  url: {inbox.url}\n  format: json\n")
    assert notify.send(fathom_env.home, "tidy", "error").ok
    got = inbox.received[0]
    assert got["headers"]["Content-Type"] == "application/json"
    body = json.loads(got["body"])
    assert body["title"] == "Fathom"
    assert body["text"] == body["message"]
    assert body["message"].startswith("Fathom: tidy failed")


def test_url_and_url_env_both_rejected(fathom_env):
    set_notify(fathom_env, "  url: http://127.0.0.1:9/x\n  url_env: X\n")
    with pytest.raises(ConfigError, match="not both"):
        load_config(fathom_env.home)


def test_secret_url_without_scheme(fathom_env):
    set_secret(fathom_env.home, "FATHOM_NOTIFY_URL", "ntfy.sh/topic")
    set_notify(fathom_env, "  url_env: FATHOM_NOTIFY_URL\n")
    sent = notify.send(fathom_env.home, "tidy", "error")
    assert not sent.ok and "http:// or https://" in sent.detail


def test_waiting_announced_when_first_notice_failed(fathom_env):
    """A wait whose notice was lost is announced on a later (skipped) run."""
    env = fathom_env
    seed_old(env)
    write_routine(env, "tidy", "Remove old pages.")
    env.model.script.append(
        call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1")
    )
    set_notify(env, "  url: http://127.0.0.1:9/down\n")  # nothing listens
    scheduled_run(env.home, "tidy")
    box = Inbox()
    try:
        cfg = env.home / "config.yaml"
        cfg.write_text(cfg.read_text().replace("http://127.0.0.1:9/down", box.url))
        scheduled_run(env.home, "tidy")  # skipped: still waits, now announced
        scheduled_run(env.home, "tidy")  # and only once
        assert [r["body"] for r in box.received] == [
            "Fathom: tidy is waiting for you (an approval or a question)."
        ]
    finally:
        box.close()


def test_repeated_error_announced_once_per_thread(fathom_env, inbox):
    set_notify(fathom_env, f"  url: {inbox.url}\n")
    for _ in range(3):
        scheduled_run(fathom_env.home, "ghost")
    assert len(inbox.received) == 1
    # A new thread (another day) is news again.
    assert notify.announce(fathom_env.home, "ghost", "error", "routine-ghost-x").ok
    assert len(inbox.received) == 2
