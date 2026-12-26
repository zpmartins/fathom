"""The web UI's Actions and Meeting screens (F-004, F-003). Offline."""

# ruff: noqa: F811
from __future__ import annotations

import subprocess
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from test_mcp_agents import fathom_env as base_env  # noqa: F401

from fathom.core.vault import Vault
from fathom.web.app import create_app

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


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


def tracked(env) -> set[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=env.vault, capture_output=True, text=True, check=True
    )
    return set(out.stdout.splitlines())


# -- actions ------------------------------------------------------------------------

PAST = (date.today() - timedelta(days=3)).isoformat()
SOON = (date.today() + timedelta(days=3)).isoformat()


def seed_actions(env) -> None:
    seed(
        env,
        "wiki/meetings/2026-12-01-sync.md",
        "# Sync\n\n"
        f"- [ ] Send the budget 👤 [[Ana]] 📅 {PAST} #initiative/atlas ^a-aaaa\n"
        f"- [ ] Book the room 👤 [[Rui]] 📅 {SOON} ^a-bbbb\n"
        "- [ ] Think about it ^a-cccc\n"
        "- [x] Old thing 👤 [[Ana]] ^a-dddd\n",
    )


def test_actions_list_with_flags_and_done_items(env, client):
    seed_actions(env)
    body = client.get("/api/actions").json()
    by_id = {i["id"]: i for i in body["items"]}
    assert set(by_id) == {"aaaa", "bbbb", "cccc", "dddd"}
    assert by_id["aaaa"]["flags"] == ["overdue"]
    assert by_id["aaaa"]["initiatives"] == ["atlas"]
    assert by_id["aaaa"]["owner"] == "Ana" and by_id["aaaa"]["due"] == PAST
    assert by_id["bbbb"]["flags"] == []
    assert by_id["cccc"]["flags"] == ["no owner", "no due date"]
    assert by_id["dddd"]["done"] and by_id["dddd"]["flags"] == []
    assert by_id["aaaa"]["path"] == "wiki/meetings/2026-12-01-sync.md"
    assert body["hand_edited"] is False
    # dated items first, by due date
    assert [i["id"] for i in body["items"]][:2] == ["aaaa", "bbbb"]


def test_tick_and_untick_edit_the_source_line_and_commit(env, client):
    seed_actions(env)
    r = client.post("/api/actions/aaaa", json={"done": True})
    assert r.status_code == 200, r.text
    assert r.json()["commit"]
    text = (env.vault / "wiki/meetings/2026-12-01-sync.md").read_text()
    assert "- [x] Send the budget" in text
    assert subjects(env)[0] == "fathom: action aaaa done"
    generated = (env.vault / "wiki/actions.md").read_text()
    assert "Send the budget" not in generated and "Book the room" in generated

    r = client.post("/api/actions/aaaa", json={"done": False})
    assert r.status_code == 200
    assert (
        "- [ ] Send the budget"
        in (env.vault / "wiki/meetings/2026-12-01-sync.md").read_text()
    )
    assert subjects(env)[0] == "fathom: action aaaa reopened"


def test_tick_keeps_owner_edits_in_their_own_commit(env, client):
    seed_actions(env)
    (env.vault / "wiki/notes.md").write_text("mine\n", encoding="utf-8")
    client.post("/api/actions/bbbb", json={"done": True})
    assert subjects(env)[:2] == ["fathom: action bbbb done", "owner edits"]


def test_tick_unknown_bad_and_duplicate_ids(env, client):
    seed_actions(env)
    assert client.post("/api/actions/zzzz", json={"done": True}).status_code == 404
    assert client.post("/api/actions/A..B", json={"done": True}).status_code == 400
    seed(env, "wiki/other.md", "- [ ] Same id ^a-bbbb\n")
    r = client.post("/api/actions/bbbb", json={"done": True})
    assert r.status_code == 409 and "more than once" in r.json()["detail"]
    items = client.get("/api/actions").json()["items"]
    flags = {i["path"]: i["flags"] for i in items}
    assert "duplicate id" in flags["wiki/other.md"]
    assert {i["path"]: i["duplicate"] for i in items if i["id"] == "bbbb"} == {
        "wiki/other.md": True,
        "wiki/meetings/2026-12-01-sync.md": True,
    }


# -- meetings -----------------------------------------------------------------------


def test_meeting_capture_end_to_end(env, client):
    r = client.post(
        "/api/meetings",
        json={"title": "Atlas  steering", "attendees": ["Ana", " ", "Ana"]},
    )
    assert r.status_code == 200, r.text
    m = r.json()
    cid = m["id"]
    assert cid.endswith(".capture") and m["status"] == "open"
    assert m["title"] == "Atlas steering" and m["attendees"] == ["Ana"]

    line = client.post(f"/api/meetings/{cid}/comments", json={"text": "Budget  cut"})
    assert line.status_code == 200 and line.json()["text"] == "Budget cut"
    client.post(f"/api/meetings/{cid}/comments", json={"text": "Ana owns it"})

    listed = client.get("/api/meetings").json()["meetings"]
    assert [(x["id"], x["status"], x["count"]) for x in listed] == [(cid, "open", 2)]
    got = client.get(f"/api/meetings/{cid}").json()
    assert [x["text"] for x in got["lines"]] == ["Budget cut", "Ana owns it"]

    # an open capture stays out of every commit, even one another change makes
    seed(env, "wiki/x.md", "x\n")
    assert f"raw/meetings/{cid}.md" not in tracked(env)

    r = client.post(f"/api/meetings/{cid}/review")
    assert r.status_code == 409  # still open

    r = client.post(f"/api/meetings/{cid}/end", json={})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sealed" and r.json()["ended"]
    assert subjects(env)[0] == "fathom: meeting capture Atlas steering"
    assert f"raw/meetings/{cid}.md" in tracked(env)

    assert (
        client.post(f"/api/meetings/{cid}/comments", json={"text": "late"}).status_code
        == 409
    )
    assert client.post(f"/api/meetings/{cid}/end", json={}).status_code == 409

    env.model.script.append(AIMessage("Notes drafted"))
    r = client.post(f"/api/meetings/{cid}/review")
    assert r.status_code == 200, r.text
    assert r.json()["thread_id"] == f"meeting-{cid}"
    assert r.json()["reply"] == "Notes drafted"
    sent = env.model.seen[-1][-1].content
    assert f"/vault/raw/meetings/{cid}.md" in str(sent)


def test_end_with_a_transcript(env, client):
    cid = client.post("/api/meetings", json={"title": "Sync"}).json()["id"]
    bad = client.post(
        f"/api/meetings/{cid}/end",
        json={"transcript": {"name": "t.docx", "text": "x"}},
    )
    assert bad.status_code == 400
    r = client.post(
        f"/api/meetings/{cid}/end",
        json={"transcript": {"name": "call.VTT", "text": "WEBVTT\n\nhello\n"}},
    )
    assert r.status_code == 200, r.text
    name = r.json()["transcript"]
    assert name.endswith(".transcript.vtt")
    assert (env.vault / "raw/meetings" / name).read_text() == "WEBVTT\n\nhello\n"
    assert f"raw/meetings/{name}" in tracked(env)


def test_meeting_ids_are_checked(env, client):
    assert client.get("/api/meetings/..%2Fwiki%2Fx").status_code in (400, 404)
    assert client.get("/api/meetings/nope.capture").status_code == 404
    assert client.get("/api/meetings/x.md").status_code == 400
    assert client.post("/api/meetings", json={"title": "   "}).status_code == 400
