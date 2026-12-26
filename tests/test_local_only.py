"""Fathom answers only the computer it runs on (ADR-0017)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app as cli_app
from fathom.web.app import create_app
from fathom.web.local_only import (
    LocalOnly,
    host_name,
    is_local_host,
    is_loopback,
    listen_address_ok,
)

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def env(base_env, monkeypatch):  # noqa: F811
    monkeypatch.delenv("FATHOM_CONTAINER", raising=False)
    return base_env


@pytest.mark.parametrize(
    "address, ok",
    [
        ("127.0.0.1", True),
        ("127.5.0.9", True),
        ("::1", True),
        ("::ffff:127.0.0.1", True),
        ("192.168.1.20", False),
        ("100.101.102.103", False),  # a Tailscale address
        ("::ffff:10.0.0.2", False),
        ("testclient", False),
        ("", False),
        (None, False),
    ],
)
def test_is_loopback(address, ok):
    assert is_loopback(address) is ok


@pytest.mark.parametrize(
    "header, ok",
    [
        ("127.0.0.1:8765", True),
        ("localhost:8765", True),
        ("LOCALHOST", True),
        ("localhost.", True),
        ("[::1]:8765", True),
        ("evil.example:8765", False),
        ("127.0.0.1.nip.io:8765", False),
        ("laptop.tailnet.ts.net", False),
        ("192.168.1.20:8765", False),
        ("", False),
        (None, False),
    ],
)
def test_is_local_host(header, ok):
    assert is_local_host(header) is ok


def test_host_name_drops_port_and_brackets():
    assert host_name("[::1]:8765") == "::1"
    assert host_name("LocalHost:1") == "localhost"


def test_listen_address(monkeypatch):
    monkeypatch.delenv("FATHOM_CONTAINER", raising=False)
    for ok in ("127.0.0.1", "localhost", "::1", "[::1]"):
        assert listen_address_ok(ok), ok
    for bad in ("0.0.0.0", "::", "192.168.1.20", "laptop.local"):
        assert not listen_address_ok(bad), bad
    monkeypatch.setenv("FATHOM_CONTAINER", "1")
    assert listen_address_ok("0.0.0.0")
    assert not listen_address_ok("192.168.1.20")


def test_local_browser_is_served(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        assert c.get("/api/health", headers=AUTH).status_code == 200


def test_another_machine_is_refused_even_with_the_token(env):
    app = create_app(env.home, TOKEN)
    with TestClient(app, client=("192.168.1.20", 50000)) as c:
        r = c.get("/api/health", headers=AUTH)
        assert r.status_code == 403
        assert "only the computer it runs on" in r.text
        assert c.get("/").status_code == 403
        assert c.post("/mcp", headers=AUTH, json={}).status_code == 403


def test_a_foreign_host_name_is_refused(env):
    """DNS rebinding: a page on another site pointing its name at 127.0.0.1."""
    with TestClient(create_app(env.home, TOKEN), base_url="http://evil.example") as c:
        assert c.get("/api/health", headers=AUTH).status_code == 403


def test_two_host_headers_are_refused(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        r = c.get(
            "/api/health",
            headers=[("host", "127.0.0.1"), ("host", "evil.example"), *AUTH.items()],
        )
        assert r.status_code == 403


def test_in_the_container_only_the_host_name_is_checked(env, monkeypatch):
    """In Docker the caller is the port proxy; compose publishes on 127.0.0.1."""
    monkeypatch.setenv("FATHOM_CONTAINER", "1")
    app = create_app(env.home, TOKEN)
    with TestClient(app, client=("172.17.0.1", 50000)) as c:
        assert c.get("/api/health", headers=AUTH).status_code == 200
    with TestClient(
        app, client=("172.17.0.1", 50000), base_url="http://evil.example"
    ) as c:
        assert c.get("/api/health", headers=AUTH).status_code == 403


async def _websocket_refused():
    sent = []

    async def inner(scope, receive, send):  # pragma: no cover - never reached
        raise AssertionError("reached the app")

    async def send(message):
        sent.append(message)

    scope = {
        "type": "websocket",
        "headers": [(b"host", b"127.0.0.1:8765")],
        "client": ("10.0.0.5", 1),
    }
    await LocalOnly(inner, check_client=True)(scope, None, send)
    return sent


def test_websocket_from_another_machine_is_closed():
    import asyncio

    assert asyncio.run(_websocket_refused()) == [
        {"type": "websocket.close", "code": 1008}
    ]


def test_serve_refuses_a_network_address(env):
    r = CliRunner().invoke(cli_app, ["serve", "--host", "0.0.0.0"])
    assert r.exit_code != 0
    assert "only the computer it runs on" in r.output


def test_service_install_refuses_a_network_web_host(env):
    cfg = env.home / "config.yaml"
    cfg.write_text(cfg.read_text() + "\nweb:\n  host: 0.0.0.0\n")
    r = CliRunner().invoke(cli_app, ["service", "install", "--print"])
    assert r.exit_code != 0
    assert "only the computer it runs on" in r.output
