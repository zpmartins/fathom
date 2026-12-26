"""The web UI's search (F-010 through F-011). Offline: keyword fallback."""

# ruff: noqa: F811
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env as base_env  # noqa: F401

from fathom.core.secrets import set_secret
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


def test_search_finds_pages_by_keyword(env, client):
    seed(
        env,
        "wiki/initiatives/atlas.md",
        "---\ntype: initiative\ntitle: Atlas\n---\n# Atlas\n\nThe tide gauge cutover slips.\n",
    )
    seed(env, "wiki/people/ana.md", "---\ntype: person\ntitle: Ana\n---\n# Ana\n")
    r = client.get("/api/search", params={"q": "tide gauge"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "keyword" and body["note"]
    assert [h["path"] for h in body["hits"]] == ["wiki/initiatives/atlas.md"]
    assert body["hits"][0]["type"] == "initiative"
    assert "tide gauge" in body["hits"][0]["snippet"].lower()
    seed(env, "wiki/overview.md", "# Overview\n\ntide gauge tide gauge tide gauge\n")
    paths = [h["path"] for h in client.get("/api/search?q=tide+gauge").json()["hits"]]
    assert paths == ["wiki/initiatives/atlas.md", "wiki/overview.md"]
    only_people = client.get("/api/search", params={"q": "tide", "type": "person"})
    assert only_people.json()["hits"] == []


def test_search_checks_its_query(client):
    assert client.get("/api/search", params={"q": "   "}).status_code == 400
    assert client.get("/api/search", params={"q": "x" * 501}).status_code == 400
    assert client.get("/api/search").status_code == 422


def test_search_masks_secrets_in_snippets(env, client):
    secret = "s3cr3t-value-98765"
    set_secret(env.home, "SOME_KEY", secret)
    seed(env, "wiki/notes.md", f"# Notes\n\nthe budget key is {secret} for now\n")
    r = client.get("/api/search", params={"q": "budget key"})
    assert r.json()["hits"] and secret not in r.text


def test_search_answers_during_a_turn(env, client):
    seed(env, "wiki/notes.md", "# Notes\n\nbuoys and more buoys\n")
    with client.app.state.web.turn_lock:
        r = client.get("/api/search", params={"q": "buoys"})
    assert r.status_code == 200 and r.json()["hits"]


def test_search_asks_for_wiki_pages_only(env, client, monkeypatch):
    from fathom.core.search import indexer as idx

    seen = {}
    real = idx.Indexer.search

    def spy(self, *a, **kw):
        seen.update(kw)
        return real(self, *a, **kw)

    monkeypatch.setattr(idx.Indexer, "search", spy)
    client.get("/api/search", params={"q": "anything"})
    assert seen.get("layer") == "wiki"
