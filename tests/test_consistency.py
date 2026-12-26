"""Whole-project consistency fixes: one set of secret names, masking of
search snippets, error details and approval rules, locked secret writes, and
the web UI's busy answers. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env as base_env  # noqa: F401

from fathom.core.redaction import (
    SECRET_KEY,
    config_secret_names,
    secret_names,
    secret_values,
)
from fathom.core.secrets import Secrets, retired_values, set_secret, unset_secret
from fathom.core.vault import Vault
from fathom.web.app import create_app

TOKEN = "test-token-123456"
SECRET = "s3cr3t-value-98765"


@pytest.fixture
def env(base_env):
    return base_env


@pytest.fixture
def client(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        yield c


def seed(env, rel: str, text: str) -> None:
    page = env.vault / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(text, encoding="utf-8")
    Vault(env.vault).commit(f"seed {rel}")


# -- one set of secret names ------------------------------------------------------


def test_config_names_cover_models_notify_backup_and_systems():
    cfg = SimpleNamespace(
        models={},
        notify=SimpleNamespace(url_env="NTFY_URL", auth_env="NTFY_TOKEN"),
        backup=SimpleNamespace(auth_env="BACKUP_TOKEN"),
    )
    systems = {"tracker": SimpleNamespace(auth_env="TRACKER_TOKEN")}
    assert config_secret_names(cfg, systems) == [
        "BACKUP_TOKEN",
        "NTFY_TOKEN",
        "NTFY_URL",
        "TRACKER_TOKEN",
    ]


def test_hub_and_web_mask_the_same_config_names(env, monkeypatch):
    from fathom.core.config import load_config
    from fathom.core.session import hub_secret_names

    cfg_file = env.home / "config.yaml"
    cfg_file.write_text(
        cfg_file.read_text(encoding="utf-8") + "\nnotify:\n  url_env: MY_NTFY_URL\n",
        encoding="utf-8",
    )
    cfg = load_config(env.home)
    assert "MY_NTFY_URL" in hub_secret_names(cfg, {})
    assert "MY_NTFY_URL" in secret_names(env.home)
    monkeypatch.setenv("MY_NTFY_URL", "https://ntfy.example/topic-abcdef")
    assert "https://ntfy.example/topic-abcdef" in secret_values(env.home)


@pytest.mark.parametrize(
    "key",
    [
        "token",
        "x-api-key",
        "Authorization",
        "proxyAuthorization",
        "client_secret",
        "passwd",
        "Cookie",
        "auth",
        "credentials",
    ],
)
def test_credential_argument_names_are_hidden(key):
    assert SECRET_KEY.search(key)


@pytest.mark.parametrize(
    "key",
    ["author", "keyword", "issue_key", "sort_key", "session_id", "authority"],
)
def test_ordinary_argument_names_stay_visible(key):
    assert not SECRET_KEY.search(key)


# -- .env writes ------------------------------------------------------------------


def test_concurrent_secret_writes_lose_nothing(tmp_path):
    def put(i: int) -> None:
        set_secret(tmp_path, f"KEY_{i}", f"value-number-{i:04d}")

    threads = [threading.Thread(target=put, args=(i,)) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    items = Secrets(tmp_path).env_items()
    assert {f"KEY_{i}" for i in range(16)} <= set(items)
    assert (tmp_path / ".env").stat().st_mode & 0o777 == 0o600


def test_replaced_and_removed_values_stay_retired(tmp_path):
    set_secret(tmp_path, "A", "first-value-1234")
    set_secret(tmp_path, "A", "second-value-5678")
    assert unset_secret(tmp_path, "A")
    assert retired_values(tmp_path) == ["first-value-1234", "second-value-5678"]
    assert (tmp_path / ".env.retired").stat().st_mode & 0o777 == 0o600
    assert not list(tmp_path.glob("*.tmp"))


# -- web: masking -----------------------------------------------------------------


def test_search_masks_a_secret_cut_by_the_snippet(env, client, monkeypatch):
    from fathom.core.search import indexer as idx

    set_secret(env.home, "SOME_KEY", SECRET)
    seed(env, "wiki/notes.md", "# Notes\n\nbuoys\n")
    real = idx.Indexer.search

    def cut(self, *a, **kw):
        result = real(self, *a, **kw)
        for h in result.hits:
            h.snippet = "the key is " + SECRET[:10]
        return result

    monkeypatch.setattr(idx.Indexer, "search", cut)
    r = client.get("/api/search", params={"q": "buoys"})
    hits = r.json()["hits"]
    assert hits and hits[0]["snippet"] == "the key is ***"


def test_error_details_are_masked(env, client):
    set_secret(env.home, "SOME_KEY", SECRET)
    r = client.get("/api/wiki/page", params={"path": f"wiki/{SECRET}.md"})
    assert r.status_code >= 400 and SECRET not in r.text


def test_a_rejected_body_is_not_echoed(env, client):
    r = client.post("/api/secrets", json={"name": "bad name", "value": SECRET})
    assert r.status_code == 422 and SECRET not in r.text
    assert r.json()["detail"][0]["loc"] == ["body", "name"]


def test_a_masked_rule_saved_back_keeps_its_value(env, client):
    set_secret(env.home, "SOME_KEY", SECRET)
    data = client.get("/api/settings/approvals").json()
    rules = data["rules"] + [
        {
            "id": None,
            "tool": "my_tool",
            "when": f"url starts_with '{SECRET}'",
            "decision": "deny",
        }
    ]
    data = client.put(
        "/api/settings/approvals",
        json={"default": data["default"], "rules": rules, "version": data["version"]},
    ).json()
    shown = next(r for r in data["rules"] if r["tool"] == "my_tool")
    assert SECRET not in shown["when"] and "***" in shown["when"]
    # Saved back unchanged (another rule edited): the stored value is kept.
    data["rules"][0]["decision"] = "deny"
    r = client.put(
        "/api/settings/approvals",
        json={
            "default": data["default"],
            "rules": data["rules"],
            "version": data["version"],
        },
    )
    assert r.status_code == 200
    text = (env.home / "approvals.yaml").read_text(encoding="utf-8")
    assert SECRET in text and "url starts_with '***'" not in text


# -- web: busy answers ------------------------------------------------------------


def test_owner_changes_during_a_turn_get_409(env, client, monkeypatch):
    import fathom.web.app as web_app

    monkeypatch.setattr(web_app, "READ_WAIT_S", 0.05)
    seed(env, "wiki/notes.md", "# Notes\n")
    page = client.get("/api/wiki/page", params={"path": "wiki/notes.md"}).json()
    with client.app.state.web.turn_lock.turn():
        r = client.put(
            "/api/wiki/page",
            json={
                "path": "wiki/notes.md",
                "text": "# Notes\n\nmore\n",
                "etag": page["etag"],
            },
        )
        assert r.status_code == 409 and "turn" in r.json()["detail"]
        r = client.post("/api/actions/abcd", json={"done": True})
        assert r.status_code == 409


def test_a_secret_saved_during_a_turn_resets_after_it(env, client, monkeypatch):
    import fathom.web.app as web_app

    monkeypatch.setattr(web_app, "READ_WAIT_S", 0.05)
    state = client.app.state.web
    closed: list[bool] = []
    state._session = SimpleNamespace(close=lambda: closed.append(True))
    with state.turn_lock.turn():
        r = client.post("/api/secrets", json={"name": "NEW_KEY", "value": "v" * 12})
        assert r.status_code == 200  # did not wait for the turn
        assert closed == [] and state._session is not None
    assert closed == [True] and state._session is None


def test_an_owner_change_waits_out_a_read(env, client, monkeypatch):
    """A read holds the lock only briefly (opening the session can take
    seconds): a page save waits for it instead of claiming a turn runs."""
    import fathom.web.app as web_app

    monkeypatch.setattr(web_app, "READ_WAIT_S", 0.05)
    seed(env, "wiki/notes.md", "# Notes\n")
    page = client.get("/api/wiki/page", params={"path": "wiki/notes.md"}).json()
    lock = client.app.state.web.turn_lock
    lock.acquire()  # a read, not a turn
    threading.Timer(0.3, lock.release).start()
    r = client.put(
        "/api/wiki/page",
        json={
            "path": "wiki/notes.md",
            "text": "# Notes\n\nmore\n",
            "etag": page["etag"],
        },
    )
    assert r.status_code == 200


def test_a_failing_close_does_not_fail_the_request(env, client, monkeypatch):
    import fathom.web.app as web_app

    monkeypatch.setattr(web_app, "READ_WAIT_S", 0.05)
    state = client.app.state.web

    def boom():
        raise RuntimeError("hub would not stop")

    state._session = SimpleNamespace(close=boom)
    r = client.post("/api/secrets", json={"name": "NEW_KEY", "value": "v" * 12})
    assert r.status_code == 200 and state._session is None


def test_a_symlinked_env_stays_a_symlink(tmp_path):
    target = tmp_path / "dotfiles" / "fathom.env"
    target.parent.mkdir()
    target.write_text("A='one-value-1234'\n")
    (tmp_path / ".env").symlink_to(target)
    set_secret(tmp_path, "B", "two-value-5678")
    assert (tmp_path / ".env").is_symlink()
    assert "two-value-5678" in target.read_text()


def test_a_multi_line_secret_is_masked_in_a_collapsed_snippet():
    from fathom.core.redaction import mask_snippet

    key = "-----BEGIN KEY-----\nabcdef123456\n-----END KEY-----"
    snippet = "the key -----BEGIN KEY----- abcdef123456 -----END KEY----- here"
    assert mask_snippet(snippet, [key]) == "the key *** here"


def test_editing_a_masked_rule_elsewhere_is_refused(env, client):
    set_secret(env.home, "SOME_KEY", SECRET)
    data = client.get("/api/settings/approvals").json()
    rules = data["rules"] + [
        {
            "id": None,
            "tool": "my_tool",
            "when": f"url starts_with '{SECRET}' and method == 'POST'",
            "decision": "deny",
        }
    ]
    data = client.put(
        "/api/settings/approvals",
        json={"default": data["default"], "rules": rules, "version": data["version"]},
    ).json()
    rule = next(r for r in data["rules"] if r["tool"] == "my_tool")
    rule["when"] = rule["when"].replace("POST", "PUT")
    r = client.put(
        "/api/settings/approvals",
        json={
            "default": data["default"],
            "rules": data["rules"],
            "version": data["version"],
        },
    )
    assert r.status_code == 422 and "approvals.yaml" in r.json()["detail"]
    assert SECRET in (env.home / "approvals.yaml").read_text(encoding="utf-8")
