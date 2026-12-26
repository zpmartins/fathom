import pytest

from fathom.core import models
from fathom.core.config import FathomConfig, ModelProfile
from fathom.core.models import chat_model_for, make_chat_model
from fathom.core.secrets import Secrets, set_secret


@pytest.fixture(autouse=True)
def _reset_override(monkeypatch):
    monkeypatch.setattr(models, "MODEL_OVERRIDE", None)


def _cfg():
    return FathomConfig(
        models={
            "main": ModelProfile(provider="anthropic", model="claude-sonnet-5-5"),
            "emb": ModelProfile(provider="openai", model="e", kind="embedding"),
        }
    )


def test_set_secret_mode_and_no_repr(tmp_path):
    set_secret(tmp_path, "X_KEY", "s3cr3t")
    assert oct((tmp_path / ".env").stat().st_mode)[-3:] == "600"
    s = Secrets(tmp_path)
    assert s.get("X_KEY") == "s3cr3t" and s.is_set("X_KEY")
    assert "s3cr3t" not in repr(s)
    assert s.get("NOPE_KEY_XYZ") is None and not s.is_set("NOPE_KEY_XYZ")


def test_set_secret_upsert_and_tightens_perms(tmp_path):
    env = tmp_path / ".env"
    env.write_text("OTHER=1\nX_KEY=old\n")
    env.chmod(0o644)
    set_secret(tmp_path, "X_KEY", "new")
    set_secret(tmp_path, "X_KEY", "newer")
    text = env.read_text()
    assert text.count("X_KEY") == 1 and "newer" in text and "OTHER=1" in text
    assert oct(env.stat().st_mode)[-3:] == "600"


def test_openai_compatible(tmp_path):
    p = ModelProfile(
        provider="openai-compatible",
        model="m",
        base_url="http://localhost:1/v1",
        api_key_env="K",
    )
    set_secret(tmp_path, "K", "k")
    m = make_chat_model(p, Secrets(tmp_path))
    assert isinstance(m, models.ChatOpenAI)
    assert str(m.openai_api_base).startswith("http://localhost:1")


def test_provider_string(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    calls = []
    monkeypatch.setattr(
        models, "init_chat_model", lambda *a, **k: calls.append((a, k)) or "M"
    )
    p = ModelProfile(provider="anthropic", model="claude-sonnet-5-5")
    assert make_chat_model(p, Secrets(tmp_path)) == "M"
    assert calls == [(("anthropic:claude-sonnet-5-5",), {})]


def test_provider_string_with_key(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        models, "init_chat_model", lambda *a, **k: calls.append((a, k)) or "M"
    )
    set_secret(tmp_path, "A_KEY", "abc")
    p = ModelProfile(provider="anthropic", model="x", api_key_env="A_KEY")
    make_chat_model(p, Secrets(tmp_path))
    assert calls[0][1] == {"api_key": "abc"}


def test_override(tmp_path):
    models.MODEL_OVERRIDE = lambda name: "FAKE"
    assert chat_model_for(_cfg(), "main", Secrets(tmp_path)) == "FAKE"


def test_unknown_and_embedding_profile(tmp_path):
    s = Secrets(tmp_path)
    with pytest.raises(KeyError, match="nope"):
        chat_model_for(_cfg(), "nope", s)
    with pytest.raises(ValueError, match="emb"):
        chat_model_for(_cfg(), "emb", s)


# ---- final review I3: provider keys come from .env by default ----


def _record(monkeypatch):
    calls = []
    monkeypatch.setattr(
        models, "init_chat_model", lambda *a, **k: calls.append((a, k)) or "M"
    )
    return calls


def test_anthropic_without_api_key_env_reads_dotenv(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    set_secret(tmp_path, "ANTHROPIC_API_KEY", "sk-from-dotenv")
    p = ModelProfile(provider="anthropic", model="claude-sonnet-5-5")
    m = make_chat_model(p, Secrets(tmp_path))  # real ChatAnthropic, no network
    assert m.anthropic_api_key.get_secret_value() == "sk-from-dotenv"


def test_dotenv_wins_over_process_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-process")
    set_secret(tmp_path, "ANTHROPIC_API_KEY", "from-dotenv")
    calls = _record(monkeypatch)
    make_chat_model(ModelProfile(provider="anthropic", model="x"), Secrets(tmp_path))
    assert calls[0][1] == {"api_key": "from-dotenv"}


def test_openai_conventional_env_and_other_providers_none(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    set_secret(tmp_path, "OPENAI_API_KEY", "ok")
    set_secret(tmp_path, "GOOGLE_API_KEY", "gk")
    calls = _record(monkeypatch)
    make_chat_model(ModelProfile(provider="openai", model="x"), Secrets(tmp_path))
    make_chat_model(ModelProfile(provider="google_genai", model="x"), Secrets(tmp_path))
    assert calls[0][1] == {"api_key": "ok"}
    assert calls[1][1] == {}


def test_explicit_api_key_env_wins_over_convention(monkeypatch, tmp_path):
    set_secret(tmp_path, "ANTHROPIC_API_KEY", "conventional")
    set_secret(tmp_path, "MY_KEY", "explicit")
    calls = _record(monkeypatch)
    p = ModelProfile(provider="anthropic", model="x", api_key_env="MY_KEY")
    make_chat_model(p, Secrets(tmp_path))
    assert calls[0][1] == {"api_key": "explicit"}


def test_a_new_home_names_no_provider_and_no_key(tmp_path):
    from fathom.core.config import load_config

    cfg = load_config(tmp_path / "home")
    assert models.model_key_names(cfg) == []
    assert cfg.models["main"].provider == "openai-compatible"
    assert cfg.models["main"].model == ""


def _emb_profile():
    return ModelProfile(
        provider="openai-compatible",
        base_url="http://x/v1",
        model="m",
        kind="embedding",
    )


def test_embeddings_for_none_when_disabled(tmp_path):
    cfg = _cfg()
    cfg.search.embedding_profile = None
    assert models.embeddings_for(cfg, Secrets(tmp_path)) is None


def test_embeddings_for_rejects_chat_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "EMBEDDINGS_OVERRIDE", None)
    cfg = _cfg()
    cfg.search.embedding_profile = "main"
    with pytest.raises(ValueError, match="not 'embedding'"):
        models.embeddings_for(cfg, Secrets(tmp_path))


def test_embeddings_for_unknown_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "EMBEDDINGS_OVERRIDE", None)
    cfg = _cfg()
    cfg.search.embedding_profile = "nope"
    with pytest.raises(KeyError):
        models.embeddings_for(cfg, Secrets(tmp_path))


def test_embeddings_for_override(monkeypatch, tmp_path):
    sentinel = object()
    monkeypatch.setattr(models, "EMBEDDINGS_OVERRIDE", lambda name: sentinel)
    cfg = _cfg()
    cfg.search.embedding_profile = "emb"
    assert models.embeddings_for(cfg, Secrets(tmp_path)) == (sentinel, "override:emb")


def test_openai_compatible_embeddings_uses_base_url(tmp_path):
    emb = models.make_embeddings(_emb_profile(), Secrets(tmp_path))
    assert emb.openai_api_base == "http://x/v1"
    assert emb.check_embedding_ctx_length is False
    assert emb.max_retries == 1
    assert emb.request_timeout == 30


def test_other_provider_embeddings_use_init_embeddings(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(
        models,
        "init_embeddings",
        lambda spec, **kw: seen.update(spec=spec, kw=kw) or "emb",
    )
    profile = ModelProfile(provider="openai", model="e", kind="embedding")
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    assert models.make_embeddings(profile, Secrets(tmp_path)) == "emb"
    assert seen == {"spec": "openai:e", "kw": {"api_key": "k"}}


def test_model_id_format():
    assert models.model_id_for(_emb_profile()) == "openai-compatible:m@http://x/v1"
    p = ModelProfile(provider="openai", model="e", kind="embedding")
    assert models.model_id_for(p) == "openai:e@"


def test_keyword_embeddings_synonyms():
    import math

    from fakes import KeywordEmbeddings

    k = KeywordEmbeddings()

    def cos(a, b):
        va, vb = k.embed_query(a), k.embed_query(b)
        return sum(x * y for x, y in zip(va, vb, strict=True)) / (
            math.hypot(*va) * math.hypot(*vb)
        )

    assert cos("budget cut", "funding reduction") > 0.9
    assert cos("budget cut", "hiring plan") < 0.2
    k.embed_documents(["a", "b"])
    assert k.calls == [["a", "b"]]
    k.fail = True
    with pytest.raises(ConnectionError):
        k.embed_query("x")
    with pytest.raises(ConnectionError):
        k.embed_documents(["x"])


# -- retired values and multi-line entries (Dec 2026 safety fixes) ---------------


def test_replaced_and_removed_values_stay_known(tmp_path):
    from fathom.core.secrets import RETIRED_FILE, unset_secret

    set_secret(tmp_path, "A_KEY", "first-value-111")
    set_secret(tmp_path, "A_KEY", "second-value-222")
    set_secret(tmp_path, "B_KEY", "bee-value-333")
    assert unset_secret(tmp_path, "B_KEY")
    known = Secrets(tmp_path).known_values()
    assert {"first-value-111", "second-value-222", "bee-value-333"} <= known
    assert oct((tmp_path / RETIRED_FILE).stat().st_mode)[-3:] == "600"
    assert "first-value-111" not in (tmp_path / ".env").read_text()


def test_set_and_unset_keep_multiline_entries_whole(tmp_path):
    from fathom.core.secrets import unset_secret

    (tmp_path / ".env").write_text(
        "# keys\nPEM='-----BEGIN KEY-----\nabc\n-----END KEY-----'\nOTHER=keep-me\n",
        encoding="utf-8",
    )
    set_secret(tmp_path, "OTHER", "new-other")
    s = Secrets(tmp_path)
    assert s.get("PEM") == "-----BEGIN KEY-----\nabc\n-----END KEY-----"
    assert s.get("OTHER") == "new-other"
    text = (tmp_path / ".env").read_text()
    assert text.index("PEM=") < text.index("OTHER=")  # replaced in place
    assert unset_secret(tmp_path, "PEM")
    text = (tmp_path / ".env").read_text()
    assert text == "# keys\nOTHER='new-other'\n"
    assert "abc" not in text
    assert (
        "-----BEGIN KEY-----\nabc\n-----END KEY-----"
        in Secrets(tmp_path).known_values()
    )


def test_a_broken_retired_file_is_never_overwritten(tmp_path):
    from fathom.core.secrets import RETIRED_FILE

    set_secret(tmp_path, "A_KEY", "first-value-111")
    (tmp_path / RETIRED_FILE).write_text('["old-value-999",]\n')
    with pytest.raises(ValueError, match="not a JSON list"):
        set_secret(tmp_path, "A_KEY", "second-value-222")
    assert (tmp_path / RETIRED_FILE).read_text() == '["old-value-999",]\n'
    assert Secrets(tmp_path).get("A_KEY") == "first-value-111"
