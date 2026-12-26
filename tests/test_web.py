"""The web UI server (F-011): token, chat, approvals, wiki edits, secrets. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import json
import os
import subprocess

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from test_mcp_agents import call
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli import app as cli
from fathom.cli.app import app as cli_app
from fathom.core.routines import routine_thread
from fathom.core.scheduler import scheduled_run
from fathom.core.session import PendingInterrupt
from fathom.core.vault import Vault
from fathom.web.app import create_app, validate_answer, vault_file
from fathom.web.auth import TOKEN_FILE, load_or_create_token, token_matches
from fathom.web.server import browser_url

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SECRET = "s3cr3t-value-98765"


@pytest.fixture
def env(base_env):
    return base_env


@pytest.fixture
def client(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update(AUTH)
        yield c


def seed(env, rel: str, text: str) -> None:
    page = env.vault / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(text, encoding="utf-8")
    Vault(env.vault).commit(f"seed {rel}")


def subjects(env) -> list[str]:
    out = subprocess.run(
        ["git", "log", "--format=%s"],
        cwd=env.vault,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.splitlines()


# -- token ------------------------------------------------------------------------


def test_every_api_call_without_the_token_is_401(env):
    """F-011: without the token, every API call returns 401."""
    app = create_app(env.home, TOKEN)
    routes = [
        (m.upper(), path)
        for path, ops in app.openapi()["paths"].items()
        if path.startswith("/api")
        for m in ops
    ]
    assert len(routes) >= 11
    with TestClient(app) as c:
        for method, path in routes:
            url = path.replace("{thread_id}", "t1")
            for headers in (
                {},
                {"Authorization": "Bearer wrong"},
                {"Authorization": TOKEN},
            ):
                r = c.request(method, url, headers=headers, json={})
                assert r.status_code == 401, (method, url, headers)
        assert c.get("/api/health", headers=AUTH).json() == {"ok": True, "dummy": False, "model_ready": False}


def test_token_file_is_private_and_stable(tmp_path):
    t = load_or_create_token(tmp_path)
    assert len(t) >= 40
    assert load_or_create_token(tmp_path) == t
    assert os.stat(tmp_path / TOKEN_FILE).st_mode & 0o777 == 0o600
    assert token_matches(f"Bearer {t}", t)
    assert not token_matches(t, t) and not token_matches(None, t)


def test_browser_url_keeps_the_token_in_the_fragment():
    assert browser_url("127.0.0.1", 8765, "abc") == "http://127.0.0.1:8765/#token=abc"
    assert browser_url("0.0.0.0", 9000, "abc").startswith("http://127.0.0.1:9000/#")


def test_app_page_needs_no_token(client):
    r = client.get("/", headers={"Authorization": ""})
    assert r.status_code == 200 and "Fathom" in r.text


def test_service_worker_is_served_fresh(env, tmp_path, monkeypatch):
    """The worker that retires 0.1.0's offline cache: no token, checked on every load."""
    from fathom.web import app as web_app

    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<title>Fathom</title>")
    (static / "sw.js").write_text("// worker")
    monkeypatch.setattr(web_app, "STATIC_DIR", static)
    with TestClient(create_app(env.home, TOKEN)) as c:
        r = c.get("/sw.js")
        assert r.status_code == 200 and r.text == "// worker"
        assert r.headers["content-type"].startswith("text/javascript")
        assert r.headers["cache-control"] == "no-cache"
        assert "cache-control" not in c.get("/").headers


# -- chat -------------------------------------------------------------------------


def test_chat_turn_and_thread_list(env, client):
    env.model.script.append(AIMessage("Hello from Fathom"))
    tid = client.post("/api/threads").json()["id"]
    r = client.post(f"/api/threads/{tid}/messages", json={"text": "hi there"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reply"] == "Hello from Fathom" and body["interrupt"] is None
    threads = client.get("/api/threads").json()["threads"]
    assert threads[0] == {"id": tid, "title": "hi there", "pending": False}
    msgs = client.get(f"/api/threads/{tid}").json()["messages"]
    assert [(m["role"], m["text"]) for m in msgs] == [
        ("user", "hi there"),
        ("assistant", "Hello from Fathom"),
    ]


def test_bad_thread_id_is_400(client):
    assert client.get("/api/threads/..%2Fx").status_code in (400, 404)
    assert (
        client.post("/api/threads/a b/messages", json={"text": "x"}).status_code == 400
    )


def test_question_in_chat_answered_through_the_api(env, client):
    env.model.script.extend(
        [
            call("ask_user", {"questions": ["Which one?"]}, "q1"),
            AIMessage("Thanks"),
        ]
    )
    r = client.post("/api/threads/q-thread/messages", json={"text": "ask me"}).json()
    intr = r["interrupt"]
    assert intr["kind"] == "question"
    assert intr["payload"]["questions"] == ["Which one?"]
    # a new message on a waiting thread is refused
    again = client.post("/api/threads/q-thread/messages", json={"text": "hello?"})
    assert again.status_code == 409
    stale = client.post(
        "/api/approvals/q-thread",
        json={"interrupt_id": "nope", "value": {"answers": ["x"]}},
    )
    assert stale.status_code == 409
    done = client.post(
        "/api/approvals/q-thread",
        json={"interrupt_id": intr["id"], "value": {"answers": ["the first"]}},
    ).json()
    assert done["reply"] == "Thanks" and done["interrupt"] is None
    assert client.get("/api/approvals").json()["pending"] == []


# -- approvals ----------------------------------------------------------------------


def test_routine_approval_appears_and_answering_resumes_the_routine(env, client):
    """F-011: an approval raised in a routine appears in the approvals panel,
    and resolving it resumes the routine."""
    seed(env, "wiki/concepts/old.md", "# Old\n")
    routines = env.home / "routines"
    routines.mkdir()
    (routines / "tidy.md").write_text("Remove old pages.", encoding="utf-8")
    env.model.script.extend(
        [
            call("delete", {"file_path": "/vault/wiki/concepts/old.md"}, "d1"),
            AIMessage("continuation ran"),
        ]
    )
    scheduled_run(env.home, "tidy")  # what `fathom serve` does on schedule
    assert (env.vault / "wiki/concepts/old.md").exists()

    pending = client.get("/api/approvals").json()["pending"]
    assert len(pending) == 1
    p = pending[0]
    assert p["thread_id"] == routine_thread("tidy")
    assert p["kind"] == "approval" and p["payload"]["tool"] == "delete"

    r = client.post(
        f"/api/approvals/{p['thread_id']}",
        json={"interrupt_id": p["id"], "value": {"type": "approve"}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["reply"] == "continuation ran"
    assert not (env.vault / "wiki/concepts/old.md").exists()
    assert client.get("/api/approvals").json()["pending"] == []
    assert (
        client.post(
            f"/api/approvals/{p['thread_id']}", json={"value": {"type": "approve"}}
        ).status_code
        == 404
    )


def test_answer_validation():
    locked = PendingInterrupt("t", "approval", {"tool": "edit_file", "always": False})
    free = PendingInterrupt("t", "approval", {"tool": "delete"})
    with pytest.raises(HTTPException):
        validate_answer(locked, {"type": "always_allow"})
    assert validate_answer(free, {"type": "always_allow"}) == {"type": "always_allow"}
    with pytest.raises(HTTPException):
        validate_answer(free, {"type": "edit", "args": "not a dict"})
    assert validate_answer(free, {"type": "reject", "comment": " no "}) == {
        "type": "reject",
        "comment": "no",
        "message": "no",
    }
    q = PendingInterrupt("t", "question", {"questions": ["a?", "b?"]})
    assert validate_answer(q, {"answers": ["x"]}) == {"answers": ["x", ""]}
    note = PendingInterrupt("t", "note", {"action": "remove"})
    with pytest.raises(HTTPException):
        validate_answer(note, {"type": "edit", "note": "x"})
    assert validate_answer(note, {"type": "save"}) == {"type": "save"}


# -- knowledge ------------------------------------------------------------------------


def test_editing_a_page_makes_an_owner_edit_commit(env, client):
    """F-011: editing a page in the UI produces an "owner edit" commit."""
    seed(env, "wiki/concepts/atlas.md", "---\ntitle: Atlas\n---\n# Atlas\n")
    seed(env, "wiki/people/ana.md", "# Ana\n\nWorks on [[atlas]].\n")
    files = client.get("/api/wiki/tree").json()["files"]
    assert {"path": "wiki/concepts/atlas.md", "editable": True} in files
    page = client.get(
        "/api/wiki/page", params={"path": "wiki/concepts/atlas.md"}
    ).json()
    assert page["frontmatter"] == {"title": "Atlas"}
    assert [b["path"] for b in page["backlinks"]] == ["wiki/people/ana.md"]

    # an unrelated owner edit outside the UI keeps its own commit
    (env.vault / "wiki/people/ana.md").write_text(
        "# Ana\n\nEdited.\n", encoding="utf-8"
    )
    r = client.put(
        "/api/wiki/page",
        json={
            "path": "wiki/concepts/atlas.md",
            "text": "# Atlas\n\nUpdated.\n",
            "etag": page["etag"],
        },
    )
    assert r.status_code == 200, r.text
    assert subjects(env)[:2] == ["owner edit: wiki/concepts/atlas.md", "owner edits"]
    assert (env.vault / "wiki/concepts/atlas.md").read_text() == "# Atlas\n\nUpdated.\n"

    # the old etag is stale now
    stale = client.put(
        "/api/wiki/page",
        json={"path": "wiki/concepts/atlas.md", "text": "x", "etag": page["etag"]},
    )
    assert stale.status_code == 409
    new = client.put(
        "/api/wiki/page", json={"path": "wiki/notes/new.md", "text": "# New\n"}
    )
    assert new.status_code == 200
    assert subjects(env)[0] == "owner edit: wiki/notes/new.md"


@pytest.mark.parametrize(
    "rel",
    [
        "../outside.md",
        "/etc/passwd.md",
        "wiki/../raw/x.md",
        ".git/config.md",
        "wiki/.hidden.md",
        "wiki/page.txt",
        "other/x.md",
        "",
    ],
)
def test_bad_page_paths_refused(env, rel):
    with pytest.raises(HTTPException):
        vault_file(Vault(env.vault), rel)


def test_raw_is_readable_not_writable_and_symlinks_refused(env, client, tmp_path):
    seed(env, "raw/docs/a.md", "# A\n")
    assert (
        client.get("/api/wiki/page", params={"path": "raw/docs/a.md"}).json()[
            "editable"
        ]
        is False
    )
    r = client.put("/api/wiki/page", json={"path": "raw/docs/a.md", "text": "x"})
    assert r.status_code == 400
    outside = tmp_path / "outside"
    outside.mkdir()
    (env.vault / "wiki").mkdir(exist_ok=True)
    (env.vault / "wiki" / "link").symlink_to(outside)
    r = client.put("/api/wiki/page", json={"path": "wiki/link/x.md", "text": "x"})
    assert r.status_code == 400
    assert not (outside / "x.md").exists()


# -- secrets ----------------------------------------------------------------------------


def test_secret_set_in_settings_is_never_returned(env, client):
    """F-011: a secret set in Settings is never returned by any endpoint."""
    r = client.post("/api/secrets", json={"name": "CRM_TOKEN", "value": SECRET})
    assert r.status_code == 200 and SECRET not in r.text
    listed = client.get("/api/secrets").json()["secrets"]
    crm = next(x for x in listed if x["name"] == "CRM_TOKEN")
    assert crm["set"] and crm["stored"]

    # the value reaches a page, a chat reply and a commit message
    page = client.put(
        "/api/wiki/page", json={"path": f"wiki/notes/{SECRET}.md", "text": SECRET}
    )
    assert page.status_code == 200
    env.model.script.append(AIMessage(f"the token is {SECRET}"))
    client.post("/api/threads/t1/messages", json={"text": f"remember {SECRET}"})

    seen = [
        client.get("/api/wiki/tree"),
        client.get("/api/wiki/page", params={"path": f"wiki/notes/{SECRET}.md"}),
        client.get("/api/threads"),
        client.get("/api/threads/t1"),
        client.get("/api/approvals"),
        client.get("/api/activity"),
        client.get("/api/secrets"),
        client.get("/api/settings/agents"),
        client.get("/api/settings/routines"),
        client.get("/api/settings/mcp"),
        client.get("/api/settings/models"),
    ]
    for resp in seen:
        assert resp.status_code == 200, resp.text
        assert SECRET not in resp.text, resp.request.url
    assert "***" in seen[3].text
    assert SECRET in (env.home / ".env").read_text()


def test_activity_lists_routine_runs_commits_and_audit(env, client):
    seed(env, "wiki/concepts/a.md", "# A\n")
    (env.home / "routines.log").write_text(
        json.dumps({"routine": "x", "outcome": "done"}) + "\nnot json\n",
        encoding="utf-8",
    )
    data = client.get("/api/activity").json()
    assert data["routine_runs"] == [{"routine": "x", "outcome": "done"}]
    assert data["commits"][0]["subject"] == "seed wiki/concepts/a.md"


# -- fathom serve ----------------------------------------------------------------------


def test_serve_starts_the_web_ui_and_prints_its_address(env, monkeypatch):
    seen = []
    monkeypatch.setattr(
        cli, "_serve_until_interrupted", lambda s, web=None: seen.append((s, web))
    )

    started = []

    class FakeWeb:
        def __init__(
            self, home, token, host, port, on_routines_changed=None, mcp_token=None
        ):
            started.append((home, token, host, port))
            assert callable(on_routines_changed)
            assert mcp_token and mcp_token != token  # /mcp has its own token

        def start(self):
            pass

    from fathom.web import server

    monkeypatch.setattr(server, "WebServer", FakeWeb)
    monkeypatch.setattr(cli, "_stdout_is_terminal", lambda: True)
    r = CliRunner().invoke(cli_app, ["serve", "--port", "9123"])
    assert r.exit_code == 0, r.output
    token = (env.home / TOKEN_FILE).read_text().strip()
    assert f"Web UI: http://127.0.0.1:9123/#token={token}" in r.stdout
    assert started == [(env.home, token, "127.0.0.1", 9123)]
    assert (
        "MCP server: http://127.0.0.1:9123/mcp (bearer token: fathom mcp token)"
        in r.stdout
    )
    assert isinstance(seen[0][1], FakeWeb)
    seen[0][0].shutdown(wait=False)


def test_serve_keeps_the_token_out_of_logs(env, monkeypatch):
    """Not a terminal (docker compose logs): the address without the token."""
    seen = []
    monkeypatch.setattr(
        cli, "_serve_until_interrupted", lambda s, web=None: seen.append(s)
    )

    class FakeWeb:
        def __init__(self, *a, **kw):
            pass

        def start(self):
            pass

    from fathom.web import server

    monkeypatch.setattr(server, "WebServer", FakeWeb)
    monkeypatch.setattr(cli, "_stdout_is_terminal", lambda: False)
    r = CliRunner().invoke(cli_app, ["serve"])
    assert r.exit_code == 0, r.output
    token = (env.home / TOKEN_FILE).read_text().strip()
    assert token not in r.stdout
    assert "Web UI: http://127.0.0.1:8765/ (token: web_token" in r.stdout
    seen[0].shutdown(wait=False)


def test_serve_no_web_runs_routines_only(env, monkeypatch):
    seen = []
    monkeypatch.setattr(
        cli, "_serve_until_interrupted", lambda s, web=None: seen.append(web)
    )
    r = CliRunner().invoke(cli_app, ["serve", "--no-web"])
    assert r.exit_code == 0, r.output
    assert "Web UI" not in r.stdout and seen == [None]
    assert not (env.home / TOKEN_FILE).exists()


def test_real_server_binds_and_stops(env):
    import socket

    import httpx

    from fathom.web.server import WebServer

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    web = WebServer(env.home, TOKEN, "127.0.0.1", port)
    web.start()
    try:
        base = f"http://127.0.0.1:{port}"
        assert httpx.get(f"{base}/api/health").status_code == 401
        assert httpx.get(f"{base}/api/health", headers=AUTH).json() == {"ok": True, "dummy": False, "model_ready": False}
    finally:
        web.stop()
    assert not web.thread.is_alive()


def test_reads_during_a_turn_answer_from_the_last_result(env, client, monkeypatch):
    """The session's SQLite connection is never used by two threads at once:
    while a turn holds it, reads return their last result marked busy."""
    import fathom.web.app as web_app

    monkeypatch.setattr(web_app, "READ_WAIT_S", 0.05)
    assert client.get("/api/approvals").json() == {"pending": [], "busy": False}
    state = client.app.state.web
    with state.turn_lock:  # a turn is running
        assert client.get("/api/approvals").json() == {"pending": [], "busy": True}
        assert client.get("/api/threads/never-read").status_code == 503


# -- review fixes -------------------------------------------------------------------


def test_every_response_forbids_framing_and_remote_loads(client):
    """No other site may frame the app; pages load nothing from other origins."""
    for r in (
        client.get("/", headers={"Authorization": ""}),
        client.get("/api/health"),
        client.get("/api/health", headers={"Authorization": ""}),  # 401 too
    ):
        assert r.headers["x-frame-options"] == "DENY"
        csp = r.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in csp
        assert "img-src 'self' data:" in csp
        assert "connect-src 'self'" in csp


def test_a_page_holding_a_secret_is_read_only(env, client):
    """Saving the masked text back would overwrite the secret value on disk."""
    client.post("/api/secrets", json={"name": "CRM_TOKEN", "value": SECRET})
    seed(env, "wiki/notes/key.md", f"# Key\n\ntoken: {SECRET}\n")
    page = client.get("/api/wiki/page", params={"path": "wiki/notes/key.md"}).json()
    assert page["redacted"] is True and page["editable"] is False
    assert SECRET not in page["text"]
    r = client.put(
        "/api/wiki/page",
        json={"path": "wiki/notes/key.md", "text": page["text"], "etag": page["etag"]},
    )
    assert r.status_code == 409 and "secret" in r.json()["detail"]
    assert SECRET in (env.vault / "wiki/notes/key.md").read_text()

    seed(env, "wiki/notes/plain.md", "# Plain\n")
    plain = client.get("/api/wiki/page", params={"path": "wiki/notes/plain.md"}).json()
    assert plain["redacted"] is False and plain["editable"] is True


def test_a_loose_token_file_is_made_private(tmp_path):
    (tmp_path / TOKEN_FILE).write_text("loose-token-value\n")
    os.chmod(tmp_path / TOKEN_FILE, 0o644)
    assert load_or_create_token(tmp_path) == "loose-token-value"
    assert os.stat(tmp_path / TOKEN_FILE).st_mode & 0o777 == 0o600
