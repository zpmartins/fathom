import asyncio
import json
import os
import socket
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from fathom.core import mcp_hub
from fathom.core.mcp_config import McpServerCfg
from fathom.core.mcp_hub import McpHub
from fathom.core.secrets import Secrets

SERVERS = Path(__file__).parent / "mcp_servers"


def _cfg(script: str, **env: str) -> McpServerCfg:
    return McpServerCfg(
        command=sys.executable, args=[str(SERVERS / script)], env=dict(env)
    )


@pytest.fixture
def make_hub(tmp_path):
    hubs: list[McpHub] = []

    def make(servers, timeout_s=60):
        hub = McpHub(servers, Secrets(tmp_path), timeout_s=timeout_s)
        hubs.append(hub)
        return hub

    yield make
    for hub in hubs:
        hub.close()


def _tool(hub, server, name):
    return next(t for t in hub.tools(server) if t.name == name)


def _log(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_tools_listed_and_called_synchronously(tmp_path, make_hub):
    log = tmp_path / "log.jsonl"
    hub = make_hub(
        {
            "mail": _cfg("fake_mail.py", FAKE_LOG=str(log)),
            "calendar": _cfg("fake_calendar.py"),
        }
    )
    assert hub.server_names() == ["calendar", "mail"]
    names = {t.name for t in hub.tools("mail")}
    assert {
        "search_messages",
        "get_message",
        "send_message",
        "forward_message",
        "trash_message",
    } <= names
    search = _tool(hub, "mail", "search_messages")
    assert search.metadata == {}  # no annotations from this server
    assert search.description
    assert "query" in search.args
    out = search.invoke({"query": "budget"})
    assert isinstance(out, str) and "m1\tana@corp.example.com" in out
    assert _log(log)[0]["args"] == {"query": "budget"}
    events = _tool(hub, "calendar", "list_events").invoke({"day": "2026-12-07"})
    assert "Budget review" in events
    assert _tool(hub, "calendar", "list_events").metadata == {}


def test_session_is_persistent(tmp_path, make_hub):
    log = tmp_path / "log.jsonl"
    hub = make_hub({"mail": _cfg("fake_mail.py", FAKE_LOG=str(log))})
    _tool(hub, "mail", "search_messages").invoke({"query": "a"})
    hub.tools("mail")  # cached: no new session
    _tool(hub, "mail", "get_message").invoke({"id": "m1"})
    pids = {entry["pid"] for entry in _log(log)}
    assert len(_log(log)) == 2 and len(pids) == 1


def test_tool_error_is_text(tmp_path, make_hub):
    hub = make_hub({"mail": _cfg("fake_mail.py")})
    out = _tool(hub, "mail", "get_message").invoke({"id": "nope"})
    assert "no message nope" in out


def test_broken_server_isolated(tmp_path, make_hub):
    hub = make_hub(
        {
            "mail": _cfg("fake_mail.py"),
            "broken": _cfg("broken.py"),
            "missing": McpServerCfg(command=str(tmp_path / "no-such-binary")),
        },
        timeout_s=10,
    )
    started = time.monotonic()
    assert hub.tools("broken") == []
    assert hub.tools("missing") == []
    assert time.monotonic() - started < 10
    assert set(hub.errors) == {"broken", "missing"}
    for line in hub.errors.values():
        assert line and "\n" not in line
    assert "search_messages" in {t.name for t in hub.tools("mail")}
    out = _tool(hub, "mail", "search_messages").invoke({"query": "invoice"})
    assert "m2" in out


def test_unknown_secret_is_a_start_error(make_hub):
    hub = make_hub({"mail": _cfg("fake_mail.py", TOKEN="${FATHOM_TEST_UNSET_X}")})
    assert hub.tools("mail") == []
    assert "FATHOM_TEST_UNSET_X" in hub.errors["mail"]


def test_call_timeout_returns_error(make_hub):
    hub = make_hub({"mail": _cfg("fake_mail.py")})
    slow = _tool(hub, "mail", "slow")  # started with time to spare (a busy machine)
    hub.timeout_s = 1
    started = time.monotonic()
    out = slow.invoke({"seconds": 5})
    assert out == "Error: mail: timed out after 1s"
    assert time.monotonic() - started < 4
    # the session still answers after a timed-out call
    assert "m1" in _tool(hub, "mail", "search_messages").invoke({"query": "budget"})


def test_results_redact_secrets(tmp_path, make_hub, monkeypatch):
    monkeypatch.setenv("FAKE_TOKEN", "tok-from-environment-123")
    hub = make_hub({"mail": _cfg("fake_mail.py", FAKE_TOKEN="${FAKE_TOKEN}")})
    out = _tool(hub, "mail", "echo_env").invoke({"name": "FAKE_TOKEN"})
    assert out == "FAKE_TOKEN=***"


def test_results_capped(make_hub):
    hub = make_hub({"mail": _cfg("fake_mail.py")})
    out = _tool(hub, "mail", "search_messages").invoke({"query": "x" * 25_000})
    assert len(out) == 20_000 + len("… (truncated)")
    assert out.endswith("… (truncated)")


def test_close_idempotent(make_hub):
    hub = make_hub({"mail": _cfg("fake_mail.py")})
    search = _tool(hub, "mail", "search_messages")
    hub.close()
    hub.close()
    assert search.invoke({"query": "a"}).startswith("Error: mail: ")
    assert not any(t.name.startswith("fathom-mcp-hub") for t in threading.enumerate())


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_start_timeout_is_an_error_and_process_reaped(tmp_path, make_hub):
    pid_file = tmp_path / "pid"
    hub = make_hub(
        {
            "hangs": _cfg("hangs.py", FAKE_LOG=str(pid_file)),
            "mail": _cfg("fake_mail.py"),
        },
        timeout_s=1,
    )
    started = time.monotonic()
    assert hub.tools("hangs") == []
    assert time.monotonic() - started < 4
    assert hub.errors["hangs"] == "timed out after 1s starting the server"
    hub.timeout_s = 60  # the real server may start slowly on a busy machine
    assert "search_messages" in {t.name for t in hub.tools("mail")}
    hub.close()
    pid = int(pid_file.read_text())
    assert not _alive(pid)


def test_ctrl_c_during_call_propagates_and_cancels(make_hub, monkeypatch):
    hub = make_hub({"mail": _cfg("fake_mail.py")})
    slow = _tool(hub, "mail", "slow")
    futures = []
    real = asyncio.run_coroutine_threadsafe

    def interrupted(coro, loop):
        fut = real(coro, loop)
        futures.append(fut)

        def result(timeout=None):
            raise KeyboardInterrupt

        fut.result = result
        return fut

    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(mcp_hub.asyncio, "run_coroutine_threadsafe", interrupted)
        slow.invoke({"seconds": 5})
    assert futures and futures[0].cancelled()


def test_calls_from_the_hub_thread_are_refused(make_hub):
    hub = make_hub({"mail": _cfg("fake_mail.py")})
    search = _tool(hub, "mail", "search_messages")

    async def from_loop():
        out = []
        for call in (lambda: search.invoke({"query": "a"}), lambda: hub.tools("mail")):
            try:
                call()
            except RuntimeError as exc:
                out.append(str(exc))
        return out

    started = time.monotonic()
    errors = asyncio.run_coroutine_threadsafe(from_loop(), hub._loop).result(5)
    assert time.monotonic() - started < 2
    assert len(errors) == 2 and all("hub's event loop" in e for e in errors)


def test_start_runs_servers_concurrently(tmp_path, make_hub):
    hub = make_hub(
        {
            "h1": _cfg("hangs.py", FAKE_LOG=str(tmp_path / "p1")),
            "h2": _cfg("hangs.py", FAKE_LOG=str(tmp_path / "p2")),
            "h3": _cfg("hangs.py", FAKE_LOG=str(tmp_path / "p3")),
            "mail": _cfg("fake_mail.py"),
        },
        timeout_s=1,
    )
    started = time.monotonic()
    hub.start(["h1", "h2", "h3", "not-configured"])
    # three 1 s timeouts one after another would take at least 3 s
    assert time.monotonic() - started < 2.5
    assert set(hub.errors) == {"h1", "h2", "h3"}
    hub.timeout_s = 60  # the real server may start slowly on a busy machine
    hub.start(["mail"])
    assert "search_messages" in {t.name for t in hub.tools("mail")}


def test_extra_secret_names_are_masked_too(tmp_path, monkeypatch):
    # A system's auth_env set only in the environment (not in .env), echoed
    # back by a server that was never given it as ${NAME}.
    monkeypatch.setenv("HR_TOKEN", "hr-env-only-token-987")
    hub = McpHub({}, Secrets(tmp_path), extra_secret_names=["HR_TOKEN"])
    try:
        assert hub.redact("got hr-env-only-token-987") == "got ***"
    finally:
        hub.close()
    plain = McpHub({}, Secrets(tmp_path))
    try:
        assert "hr-env-only-token-987" in plain.redact("got hr-env-only-token-987")
    finally:
        plain.close()


# -- over HTTP, and what a result and a tool turn into -----------------------------


@contextmanager
def _http_server(transport: str):
    """A small MCP server on a free loopback port that wants an auth header;
    yields its port."""
    import uvicorn
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer("fake-http", log_level="WARNING")

    @server.tool(annotations=ToolAnnotations(read_only_hint=False))
    def greet(name: str) -> str:
        """Say hello."""
        return f"hello {name}"

    app = server.sse_app() if transport == "sse" else server.streamable_http_app()

    async def gate(scope, receive, send):
        headers = dict(scope.get("headers", []))
        if scope["type"] == "http" and headers.get(b"x-key") != b"k-123456":
            await send({"type": "http.response.start", "status": 401, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        await app(scope, receive, send)

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()  # a client that is faster than uvicorn waits, not refused
    web = uvicorn.Server(
        uvicorn.Config(gate, log_level="error", timeout_graceful_shutdown=1)
    )
    thread = threading.Thread(target=web.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        yield sock.getsockname()[1]
    finally:
        web.should_exit = True
        thread.join(10)
        sock.close()


@pytest.mark.parametrize(
    ("transport", "path"), [("streamable_http", "/mcp"), ("sse", "/sse")]
)
def test_http_servers_get_the_headers(make_hub, monkeypatch, transport, path):
    monkeypatch.setenv("HTTP_KEY", "k-123456")
    with _http_server(transport) as port:
        url = f"http://127.0.0.1:{port}{path}"
        good = McpServerCfg(
            transport=transport, url=url, headers={"X-Key": "${HTTP_KEY}"}
        )
        bad = McpServerCfg(transport=transport, url=url)
        hub = make_hub({"good": good, "bad": bad}, timeout_s=10)
        greet = _tool(hub, "good", "greet")
        assert greet.invoke({"name": "Ana"}) == "hello Ana"
        assert greet.metadata == {"readOnlyHint": False}
        assert hub.tools("bad") == [] and hub.errors["bad"]
        hub.close()


def test_a_lost_connection_does_not_end_the_session(make_hub):
    with _http_server("streamable_http") as port:
        cfg = McpServerCfg(
            url=f"http://127.0.0.1:{port}/mcp", headers={"X-Key": "k-123456"}
        )
        hub = make_hub({"web": cfg}, timeout_s=5)
        greet = _tool(hub, "web", "greet")
        assert greet.invoke({"name": "Ana"}) == "hello Ana"
    assert greet.invoke({"name": "Ana"}).startswith("Error: web: ")
    assert not hub._tasks["web"].done()  # still there for the next call


def test_result_text():
    from mcp.types import (
        AudioContent,
        BlobResourceContents,
        CallToolResult,
        EmbeddedResource,
        ImageContent,
        ResourceLink,
        TextContent,
        TextResourceContents,
    )

    def res(contents):
        return EmbeddedResource(type="resource", resource=contents)

    blocks = [
        TextContent(type="text", text="one"),
        ImageContent(type="image", data="aGk=", mime_type="image/png"),
        AudioContent(type="audio", data="aGk=", mime_type="audio/wav"),
        ResourceLink(type="resource_link", name="r", uri="https://x.test/a.pdf"),
        res(TextResourceContents(uri="file:///a", text="two")),
        res(BlobResourceContents(uri="file:///b", blob="aGk=")),
    ]
    assert mcp_hub._as_text(CallToolResult(content=blocks)).splitlines() == [
        "one",
        "[image]",
        "[audio]",
        "[file https://x.test/a.pdf]",
        "two",
        "[file]",
    ]
    assert mcp_hub._as_text(CallToolResult(content=[])) == ""
    failed = CallToolResult(content=[], is_error=True)
    assert mcp_hub._as_text(failed) == "MCP tool returned an error with empty content."
