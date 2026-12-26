"""Setting up a model (fathom setup, Settings → Set up a model). Offline: a
server's answers come from httpx.MockTransport; no model is called."""

from __future__ import annotations

import contextlib
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import doctor, models
from fathom.core import model_setup as ms
from fathom.core.config import ModelProfile, load_config
from fathom.core.secrets import Secrets, set_secret
from fathom.core.settings import SettingsError
from fathom.web.app import create_app

runner = CliRunner()
TOKEN = "setup-token-123456"
KEY = "sk-gateway-abcdef123"
URL = "https://llm.example.com/v1"
# what `fathom init` wrote before this feature
OLD_MODELS = (
    "models:\n"
    "  main:  {provider: anthropic, model: claude-sonnet-5-5, api_key_env: ANTHROPIC_API_KEY}\n"
    "  fast:  {provider: anthropic, model: claude-haiku-5-5, api_key_env: ANTHROPIC_API_KEY}\n"
    '  local: {provider: openai-compatible, base_url: "http://localhost:11434/v1",'
    ' model: "qwen3:32b", api_key_env: OLLAMA_KEY}\n'
    "orchestrator:\n  model: main\n"
    "search:\n  embedding_profile: null\n"
)


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in (
        "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OLLAMA_KEY", "MODEL_API_KEY",
        "FATHOM_VAULT", "FATHOM_DUMMY", "UV", "UV_RUN_RECURSION_DEPTH",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(doctor, "fathom_command", lambda: "fathom")
    home, vault = tmp_path / "home", tmp_path / "vault"
    monkeypatch.setenv("FATHOM_HOME", str(home))
    assert runner.invoke(app, ["init", "--vault", str(vault)]).exit_code == 0
    return SimpleNamespace(home=home, vault=vault)


@pytest.fixture
def server(monkeypatch):
    """A gateway with two models that accepts only KEY; records each request."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers.get("authorization") != f"Bearer {KEY}":
            return httpx.Response(401, json={"error": {"message": "bad key"}})
        return httpx.Response(200, json={"data": [{"id": "large"}, {"id": "small"}]})

    real = httpx.Client
    monkeypatch.setattr(
        ms.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(handler))
    )
    return seen


def old_home(env) -> None:
    (env.home / "config.yaml").write_text(f"vault: {env.vault}\n{OLD_MODELS}")


def by_id(home) -> dict[str, doctor.Check]:
    return {c.id: c for c in doctor.run_checks(home)}


# -- a new home, and one from an older version ------------------------------------


@pytest.mark.parametrize("old", [False, True])
def test_nothing_chosen_yet_points_at_setup_not_at_a_provider(env, old):
    if old:
        old_home(env)
    c = by_id(env.home)["model:main"]
    assert c.status == "fail" and "no model chosen yet" in c.detail
    assert c.fix.startswith("fathom setup")
    assert "ANTHROPIC_API_KEY" not in c.detail + c.fix
    r = runner.invoke(app, ["init"])
    assert "choose a model: fathom setup" in r.output


def test_an_old_home_with_its_key_keeps_working(env):
    old_home(env)
    set_secret(env.home, "ANTHROPIC_API_KEY", "sk-ant-in-use")
    assert by_id(env.home)["model:main"].status == "ok"
    assert ms.default_problem(load_config(env.home), Secrets(env.home)) is None


def test_a_turn_without_a_model_says_how_to_choose_one(env):
    r = runner.invoke(app, ["ask", "hi"])
    assert r.exit_code == 1 and "Traceback" not in r.output
    assert "no chat model is set up yet: run fathom setup" in r.output


def test_openai_without_its_key_does_not_break_the_session(env):
    p = ModelProfile(provider="openai", model="gpt-5")
    m = models.make_chat_model(p, Secrets(env.home))
    with pytest.raises(models.ModelNotSetUp, match="OPENAI_API_KEY"):
        m.invoke("hi")


# -- saving -----------------------------------------------------------------------


def test_save_replaces_the_old_example_and_its_unused_profiles(env):
    old_home(env)
    saved = ms.save_model(
        env.home, provider="openai-compatible", base_url=URL + "/", model="large",
        api_key=KEY,
    )
    cfg = load_config(env.home)
    assert cfg.models["main"] == ModelProfile(
        provider="openai-compatible", base_url=URL, model="large",
        api_key_env="MODEL_API_KEY",
    )
    assert saved.removed == ["fast", "local"] and list(cfg.models) == ["main"]
    assert Secrets(env.home).get("MODEL_API_KEY") == KEY
    assert KEY not in (env.home / "config.yaml").read_text()
    assert models.model_key_names(cfg) == ["MODEL_API_KEY"]
    assert by_id(env.home)["model:main"].status == "ok"


def test_save_anthropic_and_openai_use_their_usual_key_names(env):
    ms.save_model(env.home, provider="anthropic", model="claude-x", api_key="sk-a")
    main = load_config(env.home).models["main"]
    assert (main.provider, main.api_key_env, main.base_url) == (
        "anthropic", "ANTHROPIC_API_KEY", None,
    )
    # and switching away does not hand the Anthropic key to the new server
    ms.save_model(env.home, provider="openai-compatible", base_url=URL, model="m")
    assert load_config(env.home).models["main"].api_key_env is None


def test_a_second_server_gets_its_own_key(env):
    def add(name, url, key):
        ms.save_model(
            env.home, provider="openai-compatible", base_url=url, model="m",
            api_key=key, name=name, make_default=False,
        )

    add("main", URL, "k-one")
    add("other", "https://other.example.com/v1", "k-two")
    cfg, secrets = load_config(env.home), Secrets(env.home)
    assert cfg.orchestrator.model == "main"
    assert secrets.get(cfg.models["main"].api_key_env) == "k-one"
    assert secrets.get(cfg.models["other"].api_key_env) == "k-two"
    # the default moves to a third server while "other" still reads the first key
    ms.save_model(
        env.home, provider="openai-compatible", base_url=URL, model="m",
        name="copy", make_default=False,
    )
    ms.set_default_model(env.home, "main")
    from fathom.core.settings import edit_config

    edit_config(
        env.home,
        lambda d: d["models"]["copy"].__setitem__("api_key_env", "MODEL_API_KEY"),
    )
    add("main", "https://third.example.com/v1", "k-three")
    cfg = load_config(env.home)
    assert Secrets(env.home).get("MODEL_API_KEY") == "k-one"
    assert Secrets(env.home).get(cfg.models["main"].api_key_env) == "k-three"


def test_same_server_keeps_the_key_and_a_new_model_drops_the_price(env):
    save = {"provider": "openai-compatible", "base_url": URL}
    ms.save_model(env.home, **save, model="large", api_key=KEY)
    ms.set_price(env.home, "main", {"input": 1, "output": 2})
    assert not ms.save_model(env.home, **save, model="large").price_removed
    saved = ms.save_model(env.home, **save, model="small")
    main = load_config(env.home).models["main"]
    assert saved.price_removed and main.price is None
    assert main.api_key_env == "MODEL_API_KEY" and saved.key_set


@pytest.mark.parametrize(
    "typed", ["", "llm.example.com/v1", "ftp://x/v1", "https://u:p@x/v1",
              "https://x/v1?key=1", "https://x:port/v1", "https://"],
)
def test_bad_addresses_are_refused(typed):
    with pytest.raises(SettingsError):
        ms.clean_url(typed)


def test_a_whole_call_address_is_shortened():
    assert ms.clean_url(f" {URL}/chat/completions ") == URL


# -- asking the server --------------------------------------------------------------


def listing(handler, provider="openai-compatible", url=URL, key=KEY):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return ms.list_models(provider, url, key, client)


def test_listing_messages_name_what_to_fix_and_never_the_key():
    def refuse(request):
        return httpx.Response(401, json={"error": f"{KEY} is wrong"})

    def down(request):
        raise httpx.ConnectError("no route")

    cases = {
        "refused the key": listing(refuse),
        "needs a key": listing(refuse, key=None),
        "Cannot reach": listing(down),
        "end in /v1": listing(lambda r: httpx.Response(404), url="https://x.example"),
        "still type": listing(lambda r: httpx.Response(200, text="<html>")),
        "characters": listing(refuse, key="clé"),
    }
    for words, got in cases.items():
        assert not got.ok and words in got.message and KEY not in got.message
    for odd in ([], {"data": "x"}, {"data": [1]}, {"data": None}):
        assert not listing(lambda r, odd=odd: httpx.Response(200, json=odd)).ok


def test_listing_anthropic_uses_its_own_headers():
    def handler(request):
        assert request.url.host == "api.anthropic.com"
        assert request.headers["x-api-key"] == KEY
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"data": [{"id": "claude-x"}]})

    assert listing(handler, "anthropic", "").models == ["claude-x"]


def test_a_stored_key_goes_only_to_its_own_server(env):
    ms.save_model(
        env.home, provider="openai-compatible", base_url=URL, model="m", api_key=KEY
    )
    assert ms.stored_key(env.home, "main", "openai-compatible", URL) == KEY
    evil = "https://evil.example.com/v1"
    assert ms.stored_key(env.home, "main", "openai-compatible", evil) is None


# -- the terminal wizard --------------------------------------------------------------


def test_wizard_asks_address_key_and_model(env, server):
    r = runner.invoke(app, ["setup"], input=f"1\n{URL}\n{KEY}\n2\n")
    assert r.exit_code == 0, r.output
    assert KEY not in r.output
    main = load_config(env.home).models["main"]
    assert (main.base_url, main.model) == (URL, "small")
    assert str(server[0].url) == f"{URL}/models"
    assert "fathom doctor --connect" in r.output


def test_wizard_offers_another_try_after_a_refused_key(env, server):
    r = runner.invoke(
        app, ["setup", "--url", URL], input=f"wrong\ny\n{URL}\n{KEY}\nlarge\n"
    )
    assert r.exit_code == 0, r.output
    assert "refused the key" in r.output
    assert load_config(env.home).models["main"].model == "large"


def test_wizard_with_options_only_asks_for_the_key(env, server):
    r = runner.invoke(
        app,
        ["setup", "--server", "anthropic", "--model", "claude-x", "--no-check"],
        input="\n",
    )
    assert r.exit_code == 0, r.output
    assert "fathom secret set ANTHROPIC_API_KEY" in r.output  # still to add
    assert server == []


def test_wizard_for_a_local_model_asks_for_no_key(env, server):
    r = runner.invoke(app, ["setup", "--server", "ollama"], input="\nn\nqwen3:32b\n")
    assert r.exit_code == 0, r.output
    assert "API key" not in r.output
    main = load_config(env.home).models["main"]
    assert main.base_url == "http://localhost:11434/v1" and main.api_key_env is None


def test_first_run_offers_the_wizard_first(env, server):
    r = runner.invoke(app, ["first-run"], input=f"y\n1\n{URL}\n{KEY}\n1\nq\n")
    assert r.exit_code == 0, r.output
    assert load_config(env.home).models["main"].model == "large"


# -- the web wizard ---------------------------------------------------------------------


@pytest.fixture
def client(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        yield c


def test_web_check_and_setup(env, client, server):
    assert client.get("/api/health").json()["model_ready"] is False
    data = client.get("/api/settings/models").json()
    assert data["problem"] == "missing" and data["choices"][0]["id"] == "compatible"
    assert client.get("/api/threads").status_code == 200  # no model is needed

    ask = {"provider": "openai-compatible", "base_url": URL, "api_key": KEY}
    got = client.post("/api/settings/models/check", json=ask).json()
    assert got["ok"] and got["models"] == ["large", "small"]
    bad = client.post("/api/settings/models/check", json={**ask, "base_url": "x"})
    assert bad.status_code == 422

    r = client.post("/api/settings/models/setup", json={**ask, "model": "large"})
    assert r.status_code == 200 and KEY not in r.text
    assert r.json()["saved"]["key_env"] == "MODEL_API_KEY"
    assert r.json()["problem"] is None
    assert client.get("/api/health").json()["model_ready"] is True
    # later, the stored key is used for the same server only
    again = {"provider": "openai-compatible", "base_url": URL}
    assert client.post("/api/settings/models/check", json=again).json()["ok"]
    other = {**again, "base_url": "https://other.example.com/v1"}
    assert not client.post("/api/settings/models/check", json=other).json()["ok"]
    assert "authorization" not in server[-1].headers


def test_web_turn_without_a_model_says_what_to_do(env, client):
    r = client.post("/api/threads/t-1/messages", json={"text": "hi"})
    assert r.status_code == 409, r.text
    assert r.json()["detail"].startswith("no chat model is set up yet")


# -- any OpenAI-compatible server: token counts -------------------------------------------


def sse(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    chunk = {"id": "1", "object": "chat.completion.chunk", "created": 1, "model": "m"}
    parts = [
        {**chunk, "choices": [{"index": 0, "delta": {"role": "assistant", "content": "hello"}, "finish_reason": "stop"}]}
    ]
    if body.get("stream_options"):
        usage = {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}
        parts.append({**chunk, "choices": [], "usage": usage})
    text = "".join(f"data: {json.dumps(p)}\n\n" for p in parts) + "data: [DONE]\n\n"
    return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})


def compat(handler) -> models.CompatibleChatOpenAI:
    return models.CompatibleChatOpenAI(
        base_url=URL, api_key=KEY, model="m", max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_streamed_calls_report_tokens():
    out = None
    for chunk in compat(sse).stream("hi"):
        out = chunk if out is None else out + chunk
    assert out.content == "hello" and out.usage_metadata["input_tokens"] == 7


def test_a_server_that_refuses_the_option_still_answers():
    asked = []

    def handler(request):
        asked.append("stream_options" in json.loads(request.content))
        if asked[-1]:
            return httpx.Response(
                400, json={"error": {"message": "unknown field stream_options"}}
            )
        return sse(request)

    m = compat(handler)
    assert "".join(c.content for c in m.stream("hi")) == "hello"
    assert "".join(c.content for c in m.stream("hi")) == "hello"
    assert asked == [True, False, False]  # asked once, then remembered


@pytest.mark.parametrize("model", ["gpt-5-pro", "my-codex"])
def test_models_of_the_responses_api_are_not_given_the_option(model):
    def handler(request):
        assert request.url.path.endswith("/responses")
        assert "stream_options" not in json.loads(request.content)
        return httpx.Response(200, text="", headers={"content-type": "text/event-stream"})

    m = models.CompatibleChatOpenAI(
        base_url=URL, api_key=KEY, model=model, max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with contextlib.suppress(ValueError):  # no chunk in the empty reply
        list(m.stream("hi"))


# -- found in review -----------------------------------------------------------------------


def test_the_old_ollama_example_in_use_needs_no_key(env):
    old_home(env)
    path = env.home / "config.yaml"
    path.write_text(path.read_text().replace("model: main\n", "model: local\n"))
    assert ms.default_problem(load_config(env.home), Secrets(env.home)) is None
    assert by_id(env.home)["model:local"].status == "ok"


def shared_key_home(env) -> None:
    (env.home / "config.yaml").write_text(
        f"vault: {env.vault}\nmodels:\n"
        f"  main: {{provider: openai-compatible, base_url: '{URL}', model: m, api_key_env: OPENAI_API_KEY}}\n"
        f"  other: {{provider: openai-compatible, base_url: '{URL}', model: m, api_key_env: OPENAI_API_KEY}}\n"
        "orchestrator:\n  model: main\n"
    )
    set_secret(env.home, "OPENAI_API_KEY", KEY)


@pytest.mark.parametrize("typed", ["", "sk-openai"])
def test_a_gateway_key_under_a_usual_name_is_neither_sent_nor_replaced(env, typed):
    shared_key_home(env)
    assert ms.stored_key(env.home, "main", "openai", "") is None
    saved = ms.save_model(
        env.home, provider="openai", model="gpt-5", api_key=typed, key_needed=True
    )
    secrets = Secrets(env.home)
    assert secrets.get("OPENAI_API_KEY") == KEY  # "other" still works
    assert saved.key_env == "MODEL_API_KEY"
    assert secrets.get("MODEL_API_KEY") == (typed or None)


def test_a_key_to_add_later_is_named_and_reported(env, server):
    r = runner.invoke(
        app, ["setup", "--server", "openrouter", "--model", "a/b"], input="\n\n"
    )
    assert r.exit_code == 0, r.output
    assert "fathom secret set MODEL_API_KEY" in r.output
    assert ms.default_problem(load_config(env.home), Secrets(env.home)) == "key"


@pytest.mark.parametrize(
    ("args", "says"),
    [
        (["--no-default"], "--name"),
        (["--server", "anthropic", "--url", "https://proxy.example.com/v1"], "--url"),
    ],
)
def test_options_that_would_do_something_else_are_refused(env, server, args, says):
    before = (env.home / "config.yaml").read_text()
    r = runner.invoke(app, ["setup", *args], input=f"{KEY}\n")
    assert r.exit_code == 1 and says in r.output
    assert (env.home / "config.yaml").read_text() == before and server == []


def test_a_key_that_cannot_be_stored_changes_nothing(env, monkeypatch):
    ms.save_model(
        env.home, provider="openai-compatible", base_url=URL, model="m", api_key=KEY
    )
    before = (env.home / "config.yaml").read_text()

    def fail(*a):
        raise OSError("disk full")

    monkeypatch.setattr(ms, "set_secret", fail)
    with pytest.raises(SettingsError, match="nothing was changed"):
        ms.save_model(
            env.home, provider="openai-compatible", model="n", api_key="k",
            base_url="https://new.example.com/v1",
        )
    assert (env.home / "config.yaml").read_text() == before


def test_fixes_for_other_profiles_leave_the_default_alone(env):
    cfg = load_config(env.home)
    cfg.models["small"] = ModelProfile(provider="openai", model="x")
    command = doctor._setup_command
    assert command(cfg, "main") == "fathom setup"
    assert command(cfg, "small") == "fathom setup --name small --no-default"
    assert command(cfg, "embedding") == "fathom setup --search"
    cfg.search.embedding_profile = None
    assert "Edit" in command(cfg, "embedding")


def test_a_model_set_up_in_a_terminal_reaches_the_running_server(env, client, monkeypatch):
    from langchain_core.language_models import FakeListChatModel

    send = {"json": {"text": "hi"}}
    assert client.post("/api/threads/t-1/messages", **send).status_code == 409
    ms.save_model(env.home, provider="openai-compatible", base_url=URL, model="m")

    class Fake(FakeListChatModel):
        def bind_tools(self, *a, **k):
            return self

    monkeypatch.setattr(
        models, "CompatibleChatOpenAI", lambda **k: Fake(responses=["hello"])
    )
    r = client.post("/api/threads/t-2/messages", **send)
    assert r.status_code == 200, r.text
