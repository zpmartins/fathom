"""Monitoring in LangSmith (F-051). Offline: runs go to a server on loopback."""

# ruff: noqa: F811
from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import threading
import time

import httpx
import langsmith
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from test_mcp_agents import fathom_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import doctor, dummy, tracing
from fathom.core.config import ConfigError, TracingCfg, load_config
from fathom.core.secrets import Secrets, set_secret
from fathom.core.session import FathomSession
from fathom.core.settings import SettingsError, set_section
from fathom.web.app import create_app

runner = CliRunner()
KEY = "lsv2_pt_monitoring_key_1234"


class Receiver:
    """Stands in for LangSmith: keeps every request body it gets."""

    def __init__(self, status: int = 202) -> None:
        self.bodies: list[bytes] = []
        self.requests: list[tuple[str, str]] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _answer(self, code: int, data: object) -> None:
                out = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def do_GET(self) -> None:
                outer.requests.append(("GET", self.path))
                if self.path.startswith("/sessions"):
                    ok = self.headers.get("x-api-key") == KEY
                    self._answer(200 if ok else 401, [] if ok else {})
                    return
                # no zstd: the bodies stay readable
                self._answer(200, {"instance_flags": {"zstd_compression_enabled": False}})

            def _take(self) -> None:
                if "chunked" in (self.headers.get("Transfer-Encoding") or ""):
                    body = b""
                    while size := int(self.rfile.readline(), 16):
                        body += self.rfile.read(size)
                        self.rfile.readline()
                    self.rfile.readline()
                else:
                    body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.requests.append((self.command, self.path))
                outer.bodies.append(body)
                self._answer(status, {})

            do_POST = do_PATCH = _take

            def log_message(self, *args: object) -> None:
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def text(self) -> str:
        if tracing._open.client is not None:
            tracing._open.client.flush(timeout=10)
        return b"\n".join(self.bodies).decode("utf-8", "replace")


@pytest.fixture
def receiver():
    r = Receiver()
    yield r
    tracing._close_open()
    r.server.shutdown()


def monitor(env, url: str, **more) -> None:
    set_secret(env.home, "LANGSMITH_API_KEY", KEY)
    set_section(env.home, "tracing", {"enabled": True, "endpoint": url, **more})


def turn(env, text: str = "hi", answer: str = "Hello.") -> str | None:
    env.model.script.append(AIMessage(answer))
    with FathomSession(env.home) as s:
        return s.send("t-mon", text).reply


def test_off_by_default_whatever_the_shell_says(fathom_env, receiver, monkeypatch):
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"):
        monkeypatch.setenv(name, "true")
    monkeypatch.setenv("LANGSMITH_ENDPOINT", receiver.url)
    monkeypatch.setenv("LANGSMITH_API_KEY", KEY)
    langsmith.utils.get_env_var.cache_clear()
    try:
        assert turn(fathom_env) == "Hello."
        # a model called outside any turn is not monitored either
        fathom_env.model.script.append(AIMessage("x"))
        fathom_env.model.invoke("hi")
        time.sleep(0.3)
        assert receiver.requests == [] and tracing._open.client is None
    finally:
        monkeypatch.undo()
        langsmith.utils.get_env_var.cache_clear()


def test_a_tool_called_without_a_session_is_not_sent(fathom_env, receiver):
    """``fathom mcp`` and the clipper call tools with no model run around them."""
    code = (
        "from fathom.core import mcp_server\n"
        "from langchain_core.tools import tool\n"
        "import langsmith.utils\n"
        "@tool\n"
        "def look(q: str) -> str:\n"
        "    'Look.'\n"
        "    return q\n"
        "assert look.invoke({'q': 'vault text'}) == 'vault text'\n"
        "assert not langsmith.utils.tracing_is_enabled()\n"
    )
    shell = {
        "LANGSMITH_TRACING": "true", "LANGCHAIN_TRACING_V2": "true",
        "LANGSMITH_ENDPOINT": receiver.url, "LANGSMITH_API_KEY": KEY,
    }
    subprocess.run(
        [sys.executable, "-c", code], check=True, timeout=60, env=os.environ | shell
    )
    assert receiver.requests == []


def test_a_turn_is_sent_with_its_text_and_no_secret(fathom_env, receiver):
    env = fathom_env
    set_secret(env.home, "CRM_TOKEN", 'crm-"quoted"-token')
    monitor(env, receiver.url, project="my-project")
    turn(env, 'The token is crm-"quoted"-token.', "Plan for Tidepool.")
    sent = receiver.text
    assert "Plan for Tidepool." in sent and "my-project" in sent and "t-mon" in sent
    assert '"name":"fathom"' in sent.replace(" ", "")
    assert "The token is ***." in sent
    assert "quoted" not in sent and KEY not in sent


def test_steps_only_sends_no_text(fathom_env, receiver):
    env = fathom_env
    monitor(env, receiver.url, content=False)
    env.model.script.append(
        AIMessage(
            "Looking up Marlinspike",
            tool_calls=[
                {"name": "read_file", "args": {"file_path": "/vault/Marlinspike.md"}, "id": "c1"}
            ],
            usage_metadata={"input_tokens": 777, "output_tokens": 5, "total_tokens": 782},
        )
    )
    turn(env, "About Marlinspike", "Marlinspike is on track.")
    sent = receiver.text
    assert "read_file" in sent and "777" in sent  # the steps and the tokens
    assert "Marlinspike" not in sent
    assert "You are" not in sent and "invocation_params" not in sent


def test_steps_only_keeps_an_errors_type(fathom_env, receiver):
    env = fathom_env
    monitor(env, receiver.url, content=False)

    def boom(*a, **k):
        raise ValueError("the page says Marlinspike")

    object.__setattr__(env.model, "_generate", boom)
    with FathomSession(env.home) as s, pytest.raises(ValueError, match="Marlinspike"):
        s.send("t", "hi")
    sent = receiver.text
    assert "ValueError" in sent and "Marlinspike" not in sent


def test_a_streamed_turn_is_sent_once_and_its_events_are_not(fathom_env, receiver):
    env = fathom_env
    monitor(env, receiver.url, content=False)
    env.model.script.append(AIMessage("Marlinspike"))
    with FathomSession(env.home) as s:
        events: list = []
        s.send("t", "hi", on_event=events.append)
    assert any(e["type"] == "token" for e in events)
    assert "Marlinspike" not in receiver.text


def test_runs_go_only_to_the_address_set(fathom_env, receiver, monkeypatch):
    other = Receiver()
    monkeypatch.setenv(
        "LANGSMITH_RUNS_ENDPOINTS", json.dumps({other.url: "another-key"})
    )
    langsmith.utils.get_env_var.cache_clear()
    try:
        monitor(fathom_env, receiver.url)
        turn(fathom_env)
        assert "Hello." in receiver.text
        assert other.requests == []
    finally:
        monkeypatch.undo()
        langsmith.utils.get_env_var.cache_clear()
        other.server.shutdown()


def test_turning_it_off_reaches_an_open_session(fathom_env, receiver):
    env = fathom_env
    monitor(env, receiver.url)
    env.model.script += [AIMessage("first"), AIMessage("second")]
    with FathomSession(env.home) as s:
        s.send("t", "one")
        assert "first" in receiver.text
        set_section(env.home, "tracing", {"enabled": False})
        n = len(receiver.requests)
        s.send("t", "two")
    time.sleep(0.3)
    assert len(receiver.requests) == n and tracing._open.client is None


@pytest.mark.parametrize("url", ["http://127.0.0.1:9", None])
def test_a_server_that_fails_never_stops_a_turn(fathom_env, url):
    refusing = Receiver(status=500)
    try:
        monitor(fathom_env, url or refusing.url)
        assert turn(fathom_env) == "Hello."
    finally:
        tracing._close_open()
        refusing.server.shutdown()


def test_no_key_and_dummy_mode_send_nothing(fathom_env, receiver, monkeypatch):
    env = fathom_env
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    set_section(env.home, "tracing", {"enabled": True, "endpoint": receiver.url})
    assert turn(env) == "Hello."
    assert tracing.client_for(env.home) is None
    set_secret(env.home, "LANGSMITH_API_KEY", KEY)
    assert tracing.client_for(env.home) is not None
    monkeypatch.setattr(dummy, "enabled", lambda: True)
    assert tracing.client_for(env.home) is None
    assert receiver.bodies == []


def test_an_unreachable_server_does_not_hold_the_command_line(fathom_env):
    """The process ends soon after its last turn, runs unsent or not."""
    monitor(fathom_env, "http://127.0.0.1:9")
    code = (
        "import sys; from pathlib import Path; from fathom.core import tracing\n"
        "from langchain_core.runnables import RunnableLambda\n"
        "with tracing.traced(Path(sys.argv[1])): RunnableLambda(lambda x: x).invoke(1)\n"
        "assert tracing._open.client is not None\n"
    )
    start = time.monotonic()
    subprocess.run(
        [sys.executable, "-c", code, str(fathom_env.home)],
        check=True, timeout=90, env={**os.environ, "NO_PROXY": "127.0.0.1"},
    )
    assert time.monotonic() - start < 45


@pytest.mark.parametrize(
    "endpoint",
    ["http://langsmith.example.com", "ftp://x", "https://k@x.com", "https://x.com?k=1", ""],
)
def test_addresses_that_are_refused(endpoint):
    with pytest.raises(ValueError, match="endpoint"):
        TracingCfg(endpoint=endpoint)


def test_config_line_is_checked(fathom_env):
    with pytest.raises(SettingsError, match="https"):
        set_section(fathom_env.home, "tracing", {"endpoint": "http://far.example.com"})
    path = fathom_env.home / "config.yaml"
    path.write_text(path.read_text() + "tracing: {endpoint: 'http://far.example.com'}\n")
    with pytest.raises(ConfigError, match="https"):
        load_config(fathom_env.home)


def _http(status: int, body: object) -> httpx.Client:
    return httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(status, json=body))
    )


def test_check_connection(fathom_env, receiver):
    env = fathom_env
    monitor(env, receiver.url)
    cfg, secrets = load_config(env.home).tracing, Secrets(env.home)
    assert "accepted the key" in tracing.check_connection(cfg, secrets)
    for status, body, words in (
        (401, {}, "refused the key"),
        (404, {}, "answered 404"),
        (200, {"hello": 1}, "check the address"),
    ):
        with pytest.raises(tracing.TracingError, match=words):
            tracing.check_connection(cfg, secrets, _http(status, body))
    assert receiver.bodies == []  # the test sends no run


def test_doctor(fathom_env, receiver):
    env = fathom_env

    def line(cid: str, **kw):
        return next((c for c in doctor.run_checks(env.home, **kw) if c.id == cid), None)

    assert line("monitoring").status == "info"
    set_section(env.home, "tracing", {"enabled": True, "endpoint": receiver.url})
    assert line("monitoring").status == "warn"
    set_secret(env.home, "LANGSMITH_API_KEY", KEY)
    got = line("monitoring")
    assert got.status == "ok" and receiver.url in got.detail
    assert receiver.requests == []
    got = line("connect:monitoring", connect=True, client=_http(401, {}))
    assert got.status == "warn" and "refused" in got.detail


def test_cli(fathom_env, receiver, monkeypatch):
    env = fathom_env
    monkeypatch.setenv("FATHOM_HOME", str(env.home))
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)

    def run(*args: str, **kw):
        return runner.invoke(app, ["monitoring", *args], **kw)

    assert "is off" in run("status").output
    r = run("on", "-y")
    assert r.exit_code == 1 and "fathom secret set LANGSMITH_API_KEY" in r.output
    set_secret(env.home, "LANGSMITH_API_KEY", KEY)
    r = run("on", "--endpoint", receiver.url, input="n\n")
    assert r.exit_code == 1 and "text from your vault" in r.output
    assert not load_config(env.home).tracing.enabled
    assert run("on", "--endpoint", "http://far.example.com", "-y").exit_code == 1
    assert run("on", "--endpoint", receiver.url, "--no-text", "-y").exit_code == 0
    t = load_config(env.home).tracing
    assert (t.enabled, t.endpoint, t.content) == (True, receiver.url, False)
    assert "accepted the key" in run("test").output
    assert run("off").exit_code == 0
    t = load_config(env.home).tracing
    assert not t.enabled and t.endpoint == receiver.url
    r = run("on", "--eu", "-y")
    assert load_config(env.home).tracing.endpoint == tracing.EU_ENDPOINT


def test_web_settings(fathom_env, receiver, monkeypatch):
    env = fathom_env
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    path = "/api/settings/monitoring"
    with TestClient(create_app(env.home, "tok-123456")) as c:
        assert c.get(path).status_code == 401
        c.headers["Authorization"] = "Bearer tok-123456"
        got = c.get(path).json()
        assert (got["enabled"], got["key_set"]) == (False, False)
        names = [s["name"] for s in c.get("/api/secrets").json()["secrets"]]
        assert "LANGSMITH_API_KEY" not in names  # never set up: not listed

        assert c.put(path, json={"enabled": True}).status_code == 422
        # a refused save stores nothing, the key included
        bad = {"enabled": True, "endpoint": "http://far.example.com", "api_key": KEY}
        r = c.put(path, json=bad)
        assert r.status_code == 422 and "https" in r.text and KEY not in r.text
        assert not Secrets(env.home).is_set("LANGSMITH_API_KEY")

        r = c.put(path, json={"enabled": True, "endpoint": receiver.url, "api_key": KEY})
        assert r.status_code == 200 and KEY not in r.text
        assert r.json()["enabled"] and r.json()["key_set"]
        assert KEY not in (env.home / "config.yaml").read_text()
        secrets = {s["name"]: s for s in c.get("/api/secrets").json()["secrets"]}
        assert secrets["LANGSMITH_API_KEY"]["used_by"] == ["monitoring"]
        assert "accepted the key" in c.post(path + "/test").json()["detail"]

        c.put(path, json={"api_key": "another-key-999"})
        r = c.post(path + "/test")
        assert r.status_code == 502 and "refused the key" in r.text
        assert c.put(path, json={"enabled": False}).json()["endpoint"] == receiver.url
