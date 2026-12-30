"""fathom doctor and fathom first-run: the setup checks and the owner's guided
live checks. Offline: provider answers come from httpx.MockTransport, MCP hubs
are fakes, and first-run steps go to a recording runner, never a child process
(so no model is ever started)."""

from __future__ import annotations

import contextlib
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from fathom.cli import checks as cli_checks
from fathom.cli.app import app
from fathom.core import doctor, first_run
from fathom.core.secrets import set_secret
from fathom.core.vault import Vault
from fathom.web.app import create_app

runner = CliRunner()
TOKEN = "doctor-token-123456"


@pytest.fixture(autouse=True)
def _typed_as_fathom(monkeypatch):
    monkeypatch.delenv("UV", raising=False)
    monkeypatch.delenv("UV_RUN_RECURSION_DEPTH", raising=False)
    # fixes are spelt as the command is typed here; tests pin it to `fathom`
    monkeypatch.setattr(
        doctor.shutil,
        "which",
        lambda name: f"/bin/{name}" if name in ("fathom", "git") else None,
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "FATHOM_VAULT", "TRACKER_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "home"
    vault = tmp_path / "vault"
    home.mkdir(mode=0o700)
    Vault(vault).init()
    monkeypatch.setenv("FATHOM_HOME", str(home))
    e = SimpleNamespace(home=home, vault=vault)

    def config(extra: str = "", models: str | None = None) -> None:
        models = models or (
            "  main: {provider: anthropic, model: claude-test, api_key_env: ANTHROPIC_API_KEY,"
            " price: {input: 3, output: 15}}\n"
            "  embedding: {provider: openai-compatible, base_url: 'http://localhost:11434/v1',"
            " model: nomic, kind: embedding}\n"
        )
        (home / "config.yaml").write_text(
            f"vault: {vault}\nmodels:\n{models}"
            "orchestrator:\n  model: main\n  agents_dirs: [agents]\n"
            "budget:\n  monthly_usd: 20\n" + extra,
            encoding="utf-8",
        )

    e.config = config
    config()
    return e


def by_id(checks: list[doctor.Check]) -> dict[str, doctor.Check]:
    return {c.id: c for c in checks}


def test_missing_home_stops_at_setup(tmp_path):
    checks = doctor.run_checks(tmp_path / "nowhere")
    home = by_id(checks)["home"]
    assert home.status == "fail" and "fathom init" in home.fix
    assert not doctor.summary(checks)["ready"]
    assert "model:main" not in by_id(checks)


def test_invalid_config_is_reported_not_raised(env):
    (env.home / "config.yaml").write_text("models: [oops\n", encoding="utf-8")
    c = by_id(doctor.run_checks(env.home))["config"]
    assert c.status == "fail" and "config.yaml" in c.detail


def test_open_home_warns(env):
    env.home.chmod(0o755)
    assert by_id(doctor.run_checks(env.home))["home"].status == "warn"


def test_vault_not_initialised_fails(env, tmp_path):
    env.config()
    (env.home / "config.yaml").write_text(
        (env.home / "config.yaml")
        .read_text(encoding="utf-8")
        .replace(str(env.vault), str(tmp_path / "empty")),
        encoding="utf-8",
    )
    v = by_id(doctor.run_checks(env.home))["vault"]
    assert v.status == "fail" and v.fix.startswith("fathom init --vault")


def test_missing_key_fails_then_passes(env):
    c = by_id(doctor.run_checks(env.home))["model:main"]
    assert c.status == "fail"
    assert c.fix.startswith("fathom secret set ANTHROPIC_API_KEY (or ")
    set_secret(env.home, "ANTHROPIC_API_KEY", "sk-test-abcdef")
    checks = doctor.run_checks(env.home)
    assert by_id(checks)["model:main"].status == "ok"
    assert doctor.summary(checks)["ready"]
    # no secret value ever appears in a check
    assert "sk-test-abcdef" not in json.dumps([c.as_json() for c in checks])


def test_agent_with_unknown_model_fails(env):
    d = env.home / "agents" / "mailer"
    d.mkdir(parents=True)
    (d / "agent.yaml").write_text(
        "name: mailer\ndescription: mail\nmodel: nosuch\n", encoding="utf-8"
    )
    (d / "prompt.md").write_text("Mail.", encoding="utf-8")
    c = by_id(doctor.run_checks(env.home))["model:nosuch"]
    assert c.status == "fail" and "agent mailer" in c.detail


def test_broken_agent_warns(env):
    d = env.home / "agents" / "broken"
    d.mkdir(parents=True)
    (d / "agent.yaml").write_text("name: broken\n", encoding="utf-8")
    c = by_id(doctor.run_checks(env.home))["agents"]
    assert c.status == "warn" and "broken" in c.detail


def test_embedding_profile_must_be_an_embedding(env):
    env.config(
        "search:\n  embedding_profile: main\n",
    )
    assert by_id(doctor.run_checks(env.home))["embedding"].status == "fail"
    env.config("search:\n  embedding_profile: null\n")
    assert by_id(doctor.run_checks(env.home))["embedding"].status == "info"


def test_request_limit_is_a_note(env):
    assert by_id(doctor.run_checks(env.home))["request-limit"].status == "info"
    from fathom.core.settings import set_limits

    set_limits(env.home, {"request_tokens": 5000})
    check = by_id(doctor.run_checks(env.home))["request-limit"]
    assert check.status == "ok" and "5,000" in check.detail


def test_budget_warns_without_cap_or_price(env):
    env.config(
        models="  main: {provider: anthropic, model: claude-test}\n",
    )
    b = by_id(doctor.run_checks(env.home))["budget"]
    assert b.status == "warn" and "main" in b.detail
    (env.home / "config.yaml").write_text(
        (env.home / "config.yaml")
        .read_text(encoding="utf-8")
        .replace("budget:\n  monthly_usd: 20\n", ""),
        encoding="utf-8",
    )
    b = by_id(doctor.run_checks(env.home))["budget"]
    assert b.status == "warn" and "no monthly cap" in b.detail


def test_mcp_servers_command_secret_and_listing(env):
    (env.home / "mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "gone": {"command": "no-such-binary-xyz"},
                    "tracker": {"command": "git", "env": {"TOKEN": "${TRACKER_TOKEN}"}},
                    "here": {"command": "git"},
                    "remote": {"url": "https://mcp.example.com/mcp"},
                }
            }
        ),
        encoding="utf-8",
    )
    c = by_id(doctor.run_checks(env.home))
    assert c["mcp:gone"].status == "fail" and "PATH" in c["mcp:gone"].detail
    assert c["mcp:tracker"].status == "fail" and "TRACKER_TOKEN" in c["mcp:tracker"].detail
    assert c["mcp:here"].status == "info" and "Test" in c["mcp:here"].fix
    assert c["mcp:remote"].status == "info"


def test_plugin_missing_secret_fails(env):
    env.config("plugins:\n  tracker: {}\n")
    c = by_id(doctor.run_checks(env.home)).get("plugin:tracker")
    assert c is not None and c.status == "fail"


def test_unknown_scheduled_routine_warns(env):
    env.config("routines:\n  nightly-fishing: {schedule: '0 1 * * *'}\n")
    r = by_id(doctor.run_checks(env.home))["routines"]
    assert r.status == "warn" and "nightly-fishing" in r.detail


def test_open_web_host_fails(env, monkeypatch):
    """Fathom answers only the computer it runs on (ADR-0017)."""
    monkeypatch.delenv("FATHOM_CONTAINER", raising=False)
    env.config("web:\n  host: 0.0.0.0\n")
    c = by_id(doctor.run_checks(env.home))["web-host"]
    assert c.status == "fail" and "127.0.0.1" in c.fix


# -- --connect -------------------------------------------------------------------


class FakeHub:
    def __init__(self, tools: dict[str, int], errors: dict[str, str]):
        self._tools, self.errors, self.started = tools, dict(errors), []

    def start(self, names):
        self.started += list(names)

    def tools(self, server):
        return [object()] * self._tools.get(server, 0)


def connect(env, handler, hub=None) -> dict[str, doctor.Check]:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    hub = hub or FakeHub({}, {})

    @contextlib.contextmanager
    def factory():
        yield hub

    return by_id(
        doctor.run_checks(env.home, connect=True, client=client, hub_factory=factory)
    )


def test_connect_checks_key_and_model_without_tokens(env):
    set_secret(env.home, "ANTHROPIC_API_KEY", "sk-test-abcdef")
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (request.method, str(request.url), request.headers.get("x-api-key"))
        )
        if request.url.host == "api.anthropic.com":
            return httpx.Response(200, json={"id": "claude-test"})
        return httpx.Response(200, json={"data": [{"id": "nomic"}]})

    c = connect(env, handler)
    assert c["connect:main"].status == "ok"
    assert c["connect:embedding"].status == "ok"
    # only GETs: a model is looked up, never asked anything
    assert all(m == "GET" for m, _, _ in seen)
    assert (
        "GET",
        "https://api.anthropic.com/v1/models/claude-test",
        "sk-test-abcdef",
    ) in seen


@pytest.mark.parametrize(
    ("code", "word"), [(401, "refused the key"), (404, "has no model")]
)
def test_connect_reports_bad_key_and_unknown_model(env, code, word):
    set_secret(env.home, "ANTHROPIC_API_KEY", "sk-test-abcdef")

    def handler(request):
        if request.url.host == "api.anthropic.com":
            return httpx.Response(code, json={})
        return httpx.Response(200, json={"data": [{"id": "nomic"}]})

    c = connect(env, handler)["connect:main"]
    assert c.status == "fail" and word in c.detail


def test_connect_local_server_down_or_missing_model(env):
    set_secret(env.home, "ANTHROPIC_API_KEY", "sk-test-abcdef")

    def down(request):
        if request.url.host == "api.anthropic.com":
            return httpx.Response(200, json={})
        raise httpx.ConnectError("refused")

    c = connect(env, down)["connect:embedding"]
    # search still works by words only: a warning, not a stop
    assert c.status == "warn" and "ollama serve" in c.fix
    assert "words only" in c.detail

    def other(request):
        if request.url.host == "api.anthropic.com":
            return httpx.Response(200, json={})
        return httpx.Response(200, json={"data": [{"id": "llama"}]})

    c = connect(env, other)["connect:embedding"]
    assert c.status == "warn" and "ollama pull nomic" in c.fix


def test_connect_starts_mcp_servers(env):
    set_secret(env.home, "ANTHROPIC_API_KEY", "sk-test-abcdef")
    (env.home / "mcp.json").write_text(
        json.dumps(
            {"mcpServers": {"tracker": {"command": "git"}, "chat": {"command": "git"}}}
        ),
        encoding="utf-8",
    )
    hub = FakeHub({"tracker": 7}, {"chat": "sign-in failed"})
    c = connect(
        env, lambda r: httpx.Response(200, json={"data": [{"id": "nomic"}]}), hub
    )
    assert sorted(hub.started) == ["chat", "tracker"]
    assert (
        c["connect:mcp:tracker"].status == "ok"
        and "7 tools" in c["connect:mcp:tracker"].detail
    )
    assert c["connect:mcp:chat"].status == "fail"


def test_offline_run_never_connects(env, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("no network without --connect")

    monkeypatch.setattr(httpx.Client, "send", boom)
    monkeypatch.setattr(doctor, "open_hub", boom)
    doctor.run_checks(env.home)


# -- CLI and web ------------------------------------------------------------------


def test_cli_doctor_exit_code_and_json(env):
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert "fathom secret set ANTHROPIC_API_KEY" in result.output
    set_secret(env.home, "ANTHROPIC_API_KEY", "sk-test-abcdef")
    result = runner.invoke(app, ["doctor", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["summary"]["ready"] is True
    assert {c["id"] for c in data["checks"]} >= {"python", "vault", "model:main"}


def test_web_doctor_route(env):
    with TestClient(create_app(env.home, TOKEN)) as client:
        assert client.get("/api/doctor").status_code == 401
        r = client.get("/api/doctor", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200
    body = r.json()
    assert body["connect"] is False and body["summary"]["ready"] is False
    assert any(c["id"] == "model:main" for c in body["checks"])


# -- first-run --------------------------------------------------------------------


@pytest.fixture
def ran(monkeypatch):
    calls: list[list[str]] = []
    codes: dict[str, int] = {}

    def fake(argv, env):
        calls.append(argv)
        return codes.get(argv[-1], 0)

    monkeypatch.setattr(cli_checks, "RUNNER", fake)
    return SimpleNamespace(calls=calls, codes=codes)


def test_first_run_list_runs_nothing(env, ran):
    result = runner.invoke(app, ["first-run", "--list"])
    assert result.exit_code == 0
    assert "Setup check: ○ not run" in result.output
    assert ran.calls == []


def test_first_run_asks_before_each_step_and_records(env, ran, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # not a clone: live tests and docker are skipped
    # doctor: yes, looked right; connect: skip; ask: yes, looked wrong + note; quit
    answers = "y\ny\n\ns\ny\nn\nnamed no pages\nq\n"
    result = runner.invoke(app, ["first-run"], input=answers)
    assert result.exit_code == 0, result.output
    assert [c[-1] for c in ran.calls] == ["doctor", ran.calls[1][-1]]
    assert ran.calls[1][-2] == "ask"
    rec = first_run.load(env.home)
    assert rec["doctor"]["outcome"] == "passed"
    assert rec["connect"]["outcome"] == "skipped"
    assert rec["ask"]["outcome"] == "looked-wrong"
    assert rec["ask"]["note"] == "named no pages"
    assert "daily-brief" not in rec  # quit before it
    # a passed step is not offered again
    result = runner.invoke(app, ["first-run", "--step", "doctor"])
    assert "passed on" in result.output and len(ran.calls) == 2


def test_first_run_stops_when_doctor_fails(env, ran):
    ran.codes["doctor"] = 1
    result = runner.invoke(app, ["first-run"], input="y\nmissing key\n")
    assert "Fix the ✗ lines" in result.output
    assert len(ran.calls) == 1
    assert first_run.load(env.home)["doctor"] == {
        **first_run.load(env.home)["doctor"],
        "outcome": "failed",
        "exit": 1,
        "note": "missing key",
    }


def test_first_run_skips_steps_that_cannot_run_here(env, ran, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["first-run", "--step", "inbox"])
    assert "no MCP server for mail" in result.output
    result = runner.invoke(app, ["first-run", "--step", "live-checks"])
    assert "clone" in result.output
    assert ran.calls == []
    assert first_run.load(env.home)["inbox"]["outcome"] == "skipped"


def test_first_run_reset_and_unknown_step(env, ran):
    first_run.record(env.home, "doctor", "passed")
    assert runner.invoke(app, ["first-run", "--reset"]).exit_code == 0
    assert first_run.load(env.home) == {}
    with pytest.raises(KeyError):
        first_run.record(env.home, "nope", "passed")


def test_fathom_steps_run_this_python():
    argv = cli_checks._argv(first_run.step("ask"))
    assert argv[1:3] == ["-m", "fathom"] and argv[3] == "ask"
    live = first_run.step("live-checks")
    assert live.model and live.shown() == "uv run python tests/live"
    browser = first_run.step("browser-tools")
    assert not browser.model and first_run.child_env(browser)["FATHOM_LIVE"] == "1"


def test_urls_are_shown_without_query_or_user(env):
    (env.home / "mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "remote": {"url": "https://u:p@mcp.example.com/mcp?key=abc123"}
                }
            }
        ),
        encoding="utf-8",
    )
    c = by_id(doctor.run_checks(env.home))["mcp:remote"]
    assert "https://mcp.example.com/mcp" in c.detail
    assert "abc123" not in c.detail and "u:p" not in c.detail


def test_custom_base_url_is_not_probed(env):
    env.config(
        models="  main: {provider: anthropic, model: m, base_url: 'https://proxy.example.com',"
        " api_key_env: ANTHROPIC_API_KEY}\n",
    )
    set_secret(env.home, "ANTHROPIC_API_KEY", "sk-test-abcdef")

    def handler(request):
        if request.url.host == "proxy.example.com":
            raise AssertionError("a custom base URL is not probed")
        return httpx.Response(200, json={"data": [{"id": "nomic"}]})

    c = connect(env, handler)["connect:main"]
    assert c.status == "info" and "custom base URL" in c.detail


def test_hosted_embedding_without_key_fails(env):
    env.config(
        models="  main: {provider: anthropic, model: m}\n"
        "  embedding: {provider: openai, model: text-embedding-3-small, kind: embedding}\n"
    )
    e = by_id(doctor.run_checks(env.home))["embedding"]
    assert e.status == "fail" and "OPENAI_API_KEY" in e.detail
    assert doctor._shown_url("http://[::1]:11434/v1?k=1") == "http://[::1]:11434/v1"


def test_refused_key_says_where_it_came_from_and_why(env, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-shell-old-key")

    def handler(request):
        if request.url.host == "api.anthropic.com":
            return httpx.Response(
                401,
                json={
                    "type": "error",
                    "error": {
                        "type": "authentication_error",
                        "message": "invalid x-api-key sk-shell-old-key",
                    },
                },
            )
        return httpx.Response(200, json={"data": [{"id": "nomic"}]})

    c = connect(env, handler)["connect:main"]
    assert c.status == "fail"
    assert "from your shell" in c.detail and "401 invalid x-api-key ***" in c.detail
    assert "sk-shell-old-key" not in c.detail
    assert "unset ANTHROPIC_API_KEY" in c.fix
    set_secret(env.home, "ANTHROPIC_API_KEY", "sk-env-file-key")
    c = connect(env, handler)["connect:main"]
    assert "from ~/.fathom/.env" in c.detail and "unset" not in c.fix


def test_fixes_are_spelt_as_typed_here(env, monkeypatch):
    monkeypatch.setattr(
        doctor.shutil, "which", lambda name: "/bin/git" if name == "git" else None
    )
    c = by_id(doctor.run_checks(env.home))["model:main"]
    assert c.fix.startswith("uv run fathom secret set ANTHROPIC_API_KEY (or ")
    assert first_run.step("ask").shown().startswith("uv run fathom ask 'In three")
    assert doctor.as_typed(
        "see /x/fathom notes; docker compose run fathom --help", "uv run fathom"
    ) == ("see /x/fathom notes; docker compose run fathom --help")


def test_ollama_latest_tag_counts_as_the_model(env):
    set_secret(env.home, "ANTHROPIC_API_KEY", "sk-test-abcdef")

    def handler(request):
        if request.url.host == "api.anthropic.com":
            return httpx.Response(200, json={})
        return httpx.Response(200, json={"data": [{"id": "nomic:latest"}]})

    assert connect(env, handler)["connect:embedding"].status == "ok"


def test_under_uv_run_fixes_say_uv_run(env, monkeypatch):
    monkeypatch.setenv("UV_RUN_RECURSION_DEPTH", "1")  # set by `uv run`
    assert doctor.fathom_command() == "uv run fathom"
    c = by_id(doctor.run_checks(env.home))["model:main"]
    assert c.fix.startswith("uv run fathom secret set ANTHROPIC_API_KEY (or ")
