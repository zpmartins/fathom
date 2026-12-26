"""The search (embedding) model, set up on its own (fathom setup --search,
Settings → Keys & models → Search model). Offline: a server's answers come from
httpx.MockTransport and vectors from a fake; no model is called."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from fakes import KeywordEmbeddings
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from fathom.cli import setup
from fathom.cli.app import app
from fathom.core import doctor, models
from fathom.core import model_setup as ms
from fathom.core.config import load_config
from fathom.core.search.indexer import index_status, open_indexer
from fathom.core.secrets import Secrets, set_secret
from fathom.core.session import FathomSession
from fathom.core.settings import SettingsError, set_search_model
from fathom.core.vault import Vault
from fathom.web.app import create_app

runner = CliRunner()
TOKEN = "setup-token-123456"
CHAT_KEY, KEY = "sk-chat-abcdef123", "sk-search-abcdef123"
URL = "https://vectors.example.com/v1"
CHAT = "https://llm.example.com/v1"
COMPATIBLE = "openai-compatible"
MODELS = ["chat-large", "bge-m3", "nomic-embed-text"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in (
        "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "MODEL_API_KEY",
        "EMBEDDING_MODEL_API_KEY", "FATHOM_VAULT", "FATHOM_DUMMY",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(doctor, "fathom_command", lambda: "fathom")
    monkeypatch.setattr(models, "EMBEDDINGS_OVERRIDE", None)
    home, vault = tmp_path / "home", tmp_path / "vault"
    monkeypatch.setenv("FATHOM_HOME", str(home))
    assert runner.invoke(app, ["init", "--vault", str(vault)]).exit_code == 0
    (vault / "wiki" / "note.md").write_text("---\ntype: concept\n---\n# Note\n\nboat\n")
    ms.save_model(
        home, provider=COMPATIBLE, base_url=CHAT, model="chat", api_key=CHAT_KEY
    )
    return SimpleNamespace(home=home, vault=vault)


@pytest.fixture
def server(monkeypatch):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": [{"id": m} for m in MODELS]})

    real = httpx.Client
    monkeypatch.setattr(
        ms.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(handler))
    )
    return seen


@pytest.fixture
def vectors(monkeypatch):
    """Every embedding server works; records which profile it was asked for."""
    asked: list[str] = []

    def make(profile, secrets):
        asked.append(models.model_id_for(profile))
        return KeywordEmbeddings()

    monkeypatch.setattr(models, "make_embeddings", make)
    return asked


@pytest.fixture
def client(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        yield c


def save(home, **kw):
    kw = {"provider": COMPATIBLE, "base_url": URL, "model": "bge-m3", **kw}
    return ms.save_model(home, kind="embedding", **kw)


def status(home):
    cfg = load_config(home)
    return index_status(cfg, Vault(cfg.vault), Secrets(home))


# -- the save: independent of the chat model ---------------------------------------


def test_the_search_model_has_its_own_server_and_key(env):
    before = load_config(env.home).models["main"]
    saved = save(env.home, api_key=KEY)
    cfg, secrets = load_config(env.home), Secrets(env.home)
    assert cfg.models["main"] == before and cfg.orchestrator.model == "main"
    assert secrets.get("MODEL_API_KEY") == CHAT_KEY
    p = cfg.models["embedding"]
    assert (p.base_url, p.model, p.kind) == (URL, "bge-m3", "embedding")
    assert saved.key_env == p.api_key_env == "EMBEDDING_MODEL_API_KEY"
    assert secrets.get("EMBEDDING_MODEL_API_KEY") == KEY
    # and the other way round: a new chat model leaves search as it is
    ms.save_model(env.home, provider="openai", model="gpt-5", api_key="sk-other")
    assert load_config(env.home).models["embedding"] == p
    assert Secrets(env.home).get("EMBEDDING_MODEL_API_KEY") == KEY


def test_the_same_server_shares_the_chat_key_until_another_is_typed(env):
    assert ms.stored_key(env.home, "embedding", COMPATIBLE, CHAT) == CHAT_KEY
    assert ms.stored_key(env.home, "embedding", COMPATIBLE, URL) is None
    assert save(env.home, base_url=CHAT).key_env == "MODEL_API_KEY"
    saved = save(env.home, base_url=CHAT, api_key=KEY)
    assert saved.key_env == "EMBEDDING_MODEL_API_KEY"
    secrets = Secrets(env.home)
    assert (secrets.get("MODEL_API_KEY"), secrets.get(saved.key_env)) == (CHAT_KEY, KEY)
    # a new key for the same server replaces its own
    assert save(env.home, base_url=CHAT, api_key="sk-3").key_env == saved.key_env
    assert Secrets(env.home).get(saved.key_env) == "sk-3"


def test_an_openai_key_in_use_is_not_replaced(env):
    set_secret(env.home, "OPENAI_API_KEY", "sk-old")
    saved = save(env.home, provider="openai", base_url=None, api_key=KEY)
    assert saved.key_env == "EMBEDDING_MODEL_API_KEY"
    assert Secrets(env.home).get("OPENAI_API_KEY") == "sk-old"
    assert save(env.home, provider="openai", base_url=None).key_env == saved.key_env


def test_a_local_model_drops_the_remote_key(env):
    save(env.home, api_key=KEY)
    saved = save(env.home, base_url="http://localhost:11434/v1", model="nomic")
    assert saved.key_env is None
    assert load_config(env.home).models["embedding"].api_key_env is None


def test_off_and_on_again(env):
    set_search_model(env.home, None)
    assert load_config(env.home).search.embedding_profile is None
    assert status(env.home).state == "off"
    save(env.home)
    assert load_config(env.home).search.embedding_profile == "embedding"
    with pytest.raises(SettingsError, match="chat model"):
        set_search_model(env.home, "main")
    with pytest.raises(SettingsError, match="no model profile"):
        set_search_model(env.home, "nope")


def test_a_chat_profile_is_never_overwritten(env):
    config = env.home / "config.yaml"
    config.write_text(
        config.read_text().replace(
            "embedding_profile: embedding", "embedding_profile: main"
        )
    )
    assert save(env.home).name == "embedding"
    cfg = load_config(env.home)
    assert cfg.models["main"].model == "chat"
    assert cfg.search.embedding_profile == "embedding"


def test_anthropic_has_no_embeddings(env):
    with pytest.raises(SettingsError, match="no embedding models"):
        save(env.home, provider="anthropic")
    with pytest.raises(SettingsError, match="no choice"):
        ms.choice("anthropic", "embedding")


def test_the_list_puts_embedding_models_first(server):
    got = ms.list_models(COMPATIBLE, URL, None, kind="embedding")
    assert got.suggested == ["bge-m3", "nomic-embed-text"]
    assert got.models == [*got.suggested, "chat-large"]
    assert "2 named like an embedding model" in got.message
    assert ms.list_models(COMPATIBLE, URL, None).suggested == []


# -- the index follows the model ---------------------------------------------------


def test_index_status_and_rebuild_after_a_change(env, vectors):
    save(env.home)
    assert status(env.home).state == "empty"
    cfg = load_config(env.home)
    indexer = open_indexer(cfg, Vault(cfg.vault), Secrets(env.home))
    assert indexer.sync().error is None
    indexer.close()
    ready = status(env.home)
    assert ready.state == "ready" and ready.pages >= 1
    save(env.home, model="other-embed")
    assert status(env.home).state == "outdated"


def test_a_server_that_takes_fewer_texts_is_asked_for_less(env, monkeypatch):
    class Refused(Exception):
        status_code = 422

    class Small(KeywordEmbeddings):
        def embed_documents(self, texts):
            if len(texts) > 32:
                raise Refused("batch size 64 > maximum allowed batch size 32")
            return super().embed_documents(texts)

    for i in range(70):
        (env.vault / "wiki" / f"p{i}.md").write_text(f"# P{i}\n\ntext {i}\n")
    monkeypatch.setattr(models, "make_embeddings", lambda p, s: Small())
    cfg = load_config(env.home)
    indexer = open_indexer(cfg, Vault(cfg.vault), Secrets(env.home))
    report = indexer.sync()
    indexer.close()
    assert report.error is None and report.files_indexed >= 70


# -- fathom setup --search ---------------------------------------------------------


def test_wizard_for_search(env, server, vectors, monkeypatch):
    monkeypatch.setattr(setup, "_stdin_is_tty", lambda: True)
    r = runner.invoke(app, ["setup", "--search"], input=f"3\n{URL}\n{KEY}\n1\ny\n")
    assert r.exit_code == 0, r.output
    assert KEY not in r.output and "Nowhere" in r.output
    assert "the search model (embedding) is bge-m3" in r.output
    assert "sent to vectors.example.com" in r.output and "Done:" in r.output
    assert server[-1].headers["authorization"] == f"Bearer {KEY}"
    assert status(env.home).state == "ready"
    assert load_config(env.home).models["main"].model == "chat"


def test_wizard_for_a_local_search_model_and_no_rebuild(env, server, vectors):
    args = ["setup", "--search", "--server", "ollama", "--model", "nomic-embed-text"]
    r = runner.invoke(app, args, input="\n")
    assert r.exit_code == 0, r.output
    assert "is sent to" not in r.output and "fathom reindex" in r.output
    assert vectors == []


def test_wizard_can_turn_meaning_off(env):
    r = runner.invoke(app, ["setup", "--search"], input="5\n")
    assert r.exit_code == 0 and "words only" in r.output
    assert load_config(env.home).search.embedding_profile is None
    save(env.home)
    assert runner.invoke(app, ["setup", "--search", "--server", "off"]).exit_code == 0
    assert load_config(env.home).search.embedding_profile is None
    r = runner.invoke(app, ["setup", "--search", "--name", "x"])
    assert r.exit_code == 1 and "--search takes no --name" in r.output


# -- the web UI ----------------------------------------------------------------------


def test_web_search_model(env, client, server, vectors):
    got = client.get("/api/settings/search").json()
    assert got["profile"] == "embedding" and got["index"]["state"] == "empty"
    assert "anthropic" not in [c["id"] for c in got["choices"]]

    ask = {
        "provider": COMPATIBLE, "base_url": URL, "api_key": KEY, "kind": "embedding",
    }
    listing = client.post("/api/settings/models/check", json=ask).json()
    assert listing["suggested"] == ["bge-m3", "nomic-embed-text"]
    r = client.post("/api/settings/models/setup", json={**ask, "model": "bge-m3"})
    assert r.status_code == 200 and KEY not in r.text
    assert r.json()["saved"]["key_env"] == "EMBEDDING_MODEL_API_KEY"
    # the stored key goes to its own server only
    again = {k: v for k, v in ask.items() if k != "api_key"}
    client.post("/api/settings/models/check", json=again)
    assert server[-1].headers["authorization"] == f"Bearer {KEY}"
    client.post(
        "/api/settings/models/check", json={**again, "base_url": "https://x.example/v1"}
    )
    assert "authorization" not in server[-1].headers

    r = client.post("/api/settings/search/reindex")
    assert r.status_code == 200 and r.json()["index"]["state"] == "ready"
    r = client.put("/api/settings/search", json={"name": None})
    assert r.json()["profile"] is None and r.json()["index"]["state"] == "off"
    bad = client.put("/api/settings/search", json={"name": "main"})
    assert bad.status_code == 422


def test_web_reindex_says_why_it_failed_without_the_key(env, client, monkeypatch):
    save(env.home, api_key=KEY)

    class Down(KeywordEmbeddings):
        def embed_documents(self, texts):
            raise RuntimeError(f"bad key {KEY}")

    monkeypatch.setattr(models, "make_embeddings", lambda p, s: Down())
    r = client.post("/api/settings/search/reindex")
    assert r.status_code == 502 and "bad key" in r.text and KEY not in r.text


def test_a_running_server_takes_up_a_search_model_set_in_a_terminal(
    env, client, vectors
):
    assert client.get("/api/threads").status_code == 200  # opens the session
    assert client.app.state.web._session is not None
    save(env.home, model="new-embed")
    page = {"path": "wiki/new.md", "text": "# New\n", "etag": None}
    assert client.put("/api/wiki/page", json=page).status_code == 200
    assert client.app.state.web._session is None
    # the old session did not build the index for the old model
    assert status(env.home).state == "empty"


# -- one build at a time, with the model chosen last --------------------------------


def test_a_second_sync_leaves_a_running_build_alone(env, vectors):
    save(env.home)
    cfg = load_config(env.home)
    first, second = (
        open_indexer(cfg, Vault(cfg.vault), Secrets(env.home)) for _ in range(2)
    )
    with first._only_sync(None) as mine:
        assert mine
        report = second.sync(wait_s=0)
        assert report.error is None and report.files_indexed == 0
    assert status(env.home).state == "empty"
    assert second.sync(wait_s=0).files_indexed > 0
    first.close()
    second.close()


def test_an_open_session_does_not_bring_the_old_model_back(env, vectors):
    save(env.home, model="old-embed")
    with FathomSession(env.home) as session:
        assert session._sync_index() == [] and status(env.home).state == "ready"
        save(env.home, model="new-embed")
        cfg = load_config(env.home)
        indexer = open_indexer(cfg, Vault(cfg.vault), Secrets(env.home))
        indexer.sync()
        indexer.close()
        assert session._sync_index() == []
    assert status(env.home).state == "ready"


def test_a_key_added_in_a_terminal_reaches_the_running_server(env, client):
    save(env.home, provider="openai", base_url=None, key_needed=True)
    assert client.get("/api/threads").status_code == 200
    state = client.app.state.web
    assert not state._search_model_changed()
    set_secret(env.home, "OPENAI_API_KEY", KEY)
    assert state._search_model_changed()


def test_index_status_of_an_old_or_unusable_setup(env, vectors, monkeypatch):
    save(env.home)
    cfg = load_config(env.home)
    indexer = open_indexer(cfg, Vault(cfg.vault), Secrets(env.home))
    indexer.sync()
    indexer.store._conn.execute("update meta set value = '2' where key = 'schema'")
    indexer.store._conn.execute("alter table chunks drop column communities")
    indexer.store._conn.commit()
    indexer.close()
    assert status(env.home).state == "outdated"

    (env.vault / ".index" / "index.sqlite").unlink()

    def broken(profile, secrets):
        raise ValueError("Missing credentials")

    monkeypatch.setattr(models, "make_embeddings", broken)
    s = status(env.home)
    assert s.state == "problem" and "Missing credentials" in s.note


def test_a_chat_key_does_not_replace_the_search_key(env):
    save(env.home, provider="openai", base_url=None, api_key=KEY)
    assert Secrets(env.home).get("OPENAI_API_KEY") == KEY
    saved = ms.save_model(env.home, provider="openai", model="gpt-5", api_key="sk-b")
    assert saved.key_env == "MODEL_API_KEY"
    assert Secrets(env.home).get("OPENAI_API_KEY") == KEY


def test_a_kept_search_model_is_not_overwritten_while_search_is_off(env):
    save(env.home, api_key=KEY)
    set_search_model(env.home, None)
    saved = save(env.home, base_url="http://localhost:11434/v1", model="nomic")
    cfg = load_config(env.home)
    assert saved.name == cfg.search.embedding_profile == "search"
    assert cfg.models["embedding"].base_url == URL


def test_local_names_of_other_machines_are_not_this_computer(env, server, vectors):
    assert models.is_this_computer("http://localhost:1/v1")
    assert models.is_this_computer("http://[::1]:1/v1")
    args = ["setup", "--search", "--server", "compatible", "--model", "bge-m3"]
    r = runner.invoke(app, [*args, "--url", "http://gpu-box.local:8000/v1"], input="\n")
    assert r.exit_code == 0 and "sent to gpu-box.local" in r.output
