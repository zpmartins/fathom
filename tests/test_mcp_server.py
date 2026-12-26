"""Fathom as an MCP server (F-012), read group. Offline, on the demo vault."""

from __future__ import annotations

import json

import anyio
import pytest
from mcp import Client
from mcp.types import Implementation

from fathom import __version__
from fathom.core import demo
from fathom.core.config import load_config
from fathom.core.mcp_server import READ_TOOLS, build_server, exposed_groups
from fathom.core.secrets import set_secret

SECRET = "mcp-secret-value-24680"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("mcp")
    home = root / "home"
    home.mkdir()
    (home / "config.yaml").write_text(
        f"vault: {root / 'old'}\n"
        "models:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: main\n"
        "search:\n  embedding_profile: null\n",
        encoding="utf-8",
    )
    mp = pytest.MonkeyPatch()
    mp.setenv("FATHOM_HOME", str(home))
    mp.delenv("FATHOM_VAULT", raising=False)
    demo.seed_demo(home, root / "vault")
    mp.undo()
    set_secret(home, "CRM_TOKEN", SECRET)
    page = root / "vault" / "wiki" / "people" / "alex-moreno.md"
    page.write_text(page.read_text() + f"\nOld token {SECRET}\n", encoding="utf-8")
    return home


def call(home, tool: str, args: dict | None = None, client: str = "test-client"):
    """Run one tool through a real MCP client session; the text it returns."""

    async def go():
        server = build_server(home)
        try:
            async with Client(
                server, client_info=Implementation(name=client, version="1")
            ) as s:
                if tool == "__list__":
                    return [t.name for t in (await s.list_tools()).tools]
                if tool.startswith("fathom://"):
                    res = await s.read_resource(tool)
                    return res.contents[0].text
                res = await s.call_tool(tool, args or {})
                return "\n".join(c.text for c in res.content)
        finally:
            server.reader.close()

    return anyio.run(go)


def audit(home) -> list[dict]:
    lines = (home / "audit.jsonl").read_text().splitlines()
    return [json.loads(x) for x in lines if '"fathom-mcp"' in x]


def test_default_config_lists_only_the_read_tools(world):
    assert sorted(call(world, "__list__")) == sorted(READ_TOOLS)


def test_unbuilt_groups_are_reported_not_exposed(world):
    cfg = load_config(world).model_copy(
        update={"mcp_server": {"expose": ["read", "nope"]}}
    )
    on, warnings = exposed_groups(cfg)
    assert on == ["read"]
    assert warnings == ["mcp_server.expose: unknown group 'nope'"]
    off = load_config(world).model_copy(update={"mcp_server": {"expose": []}})
    assert build_server(world, off)._tool_manager.list_tools() == []


def test_search_read_and_list(world):
    hits = call(world, "search_knowledge", {"query": "Atlas"})
    assert "[[atlas]]" in hits
    page = call(world, "read_page", {"page": "[[Alex Moreno]]"})
    assert page.startswith("# wiki/people/alex-moreno.md") and "type: person" in page
    assert call(world, "read_page", {"page": "nobody-here"}) == "No page nobody-here"
    people = call(world, "list_pages", {"folder": "people"})
    assert "- [[alex-moreno]] (person)" in people and "[[atlas]]" not in people


def test_secrets_are_masked_in_every_result(world):
    page = call(world, "read_page", {"page": "alex-moreno"})
    assert SECRET not in page and "Old token ***" in page
    hits = call(world, "search_knowledge", {"query": "Old token"})
    assert SECRET not in hits


def test_pages_outside_the_wiki_are_never_read(world, tmp_path):
    vault = load_config(world).vault
    assert call(world, "read_page", {"page": "raw/email/x.md"}).startswith("No page")
    assert call(world, "read_page", {"page": "wiki/../AGENTS.md"}).startswith("No page")
    outside = tmp_path / "secret.md"
    outside.write_text("# outside\n", encoding="utf-8")
    link = vault / "wiki" / "concepts" / "linked.md"
    link.symlink_to(outside)
    try:
        assert call(world, "read_page", {"page": "linked"}).startswith("No page")
    finally:
        link.unlink()


def test_status_people_actions_and_activity(world):
    table = call(world, "initiative_status")
    assert "[[atlas]]" in table.splitlines()[1] or "[[atlas]]" in table
    atlas = call(world, "initiative_status", {"name": "atlas"})
    assert "type: initiative" in atlas
    assert "[[harbor]]" in call(world, "platform_status")
    person = call(world, "get_person", {"name": "Alex Moreno"})
    assert "## Involved in" in person and "open tasks on" in person
    assert call(world, "get_person", {"name": "Nobody"}) == "No person named Nobody"
    actions = call(world, "list_actions", {})
    assert "^a-" in actions
    activity = call(world, "recent_activity", {"days": 90})
    assert "## Vault changes" in activity and "## Routine runs" in activity
    assert "daily-brief: done" in activity
    assert "[[" in call(world, "graph_neighbors", {"node": "atlas"})


def test_resources(world):
    assert "Atlas" in call(world, "fathom://initiatives/atlas")
    assert "type: person" in call(world, "fathom://wiki/alex-moreno")
    assert call(world, "fathom://index")


def test_calls_are_audited_with_the_client_name(world):
    before = len(audit(world))
    call(world, "read_page", {"page": "atlas"}, client="Claude Desktop")
    line = audit(world)[before]
    assert line["agent"] == "mcp-client:Claude Desktop"
    assert line["tool"] == "read_page" and line["decision"] == "allow"
    assert line["rule"] and "fathom-mcp" in line["rule"]


def test_the_policy_decides_ask_and_deny(world):
    policy = world / "approvals.yaml"
    saved = policy.read_text()
    try:
        policy.write_text(
            "default: ask\nrules:\n"
            "  - {source: fathom-mcp, tool: read_page, decision: deny}\n",
            encoding="utf-8",
        )
        assert call(world, "read_page", {"page": "atlas"}).startswith(
            "Denied by Fathom's approval policy"
        )
        out = call(world, "list_pages", {})
        assert out.startswith("Not run: Fathom's approval policy asks")
        assert "{source: fathom-mcp, tool: list_pages, decision: allow}" in out
        assert [x["decision"] for x in audit(world)[-2:]] == ["deny", "deny"]
        assert audit(world)[-1]["policy_decision"] == "ask"
    finally:
        policy.write_text(saved, encoding="utf-8")


# -- over HTTP, inside fathom serve's app ----------------------------------------

WEB = "web-token-1234567890"
MCP_TOKEN = "mcp-token-0987654321"
ACCEPT = {"Accept": "application/json, text/event-stream"}


def _rpc(client, method, params, token, session=None, id_=1):
    headers = {**ACCEPT, "Authorization": f"Bearer {token}"}
    if session:
        headers["mcp-session-id"] = session
    body = {"jsonrpc": "2.0", "method": method, "params": params}
    if id_ is not None:
        body["id"] = id_
    return client.post("/mcp", json=body, headers=headers)


def _result(r) -> dict:
    data = [ln[5:].strip() for ln in r.text.splitlines() if ln.startswith("data:")]
    return json.loads(data[-1] if data else r.text)


def test_http_mcp_needs_its_own_token(world):
    from fastapi.testclient import TestClient

    from fathom.web.app import create_app

    init = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "http-client", "version": "1"},
    }
    with TestClient(create_app(world, WEB, mcp_token=MCP_TOKEN)) as c:
        assert _rpc(c, "initialize", init, WEB).status_code == 401
        assert c.post("/mcp", json={}).status_code == 401
        # nor does the MCP token open the UI's API
        api = c.get("/api/threads", headers={"Authorization": f"Bearer {MCP_TOKEN}"})
        assert api.status_code == 401
        r = _rpc(c, "initialize", init, MCP_TOKEN)
        assert r.status_code == 200, r.text
        session = r.headers.get("mcp-session-id")
        assert _result(r)["result"]["serverInfo"] == {
            "name": "fathom",
            "version": __version__,
        }
        _rpc(c, "notifications/initialized", {}, MCP_TOKEN, session, id_=None)
        r = _rpc(
            c,
            "tools/call",
            {"name": "read_page", "arguments": {"page": "alex-moreno"}},
            MCP_TOKEN,
            session,
            id_=2,
        )
        text = _result(r)["result"]["content"][0]["text"]
        assert "type: person" in text and SECRET not in text
    assert audit(world)[-1]["agent"] == "mcp-client:http-client"


def test_without_an_mcp_token_there_is_no_mcp_route(world):
    from fastapi.testclient import TestClient

    from fathom.web.app import create_app

    with TestClient(create_app(world, WEB)) as c:
        r = c.post("/mcp", json={}, headers={"Authorization": f"Bearer {WEB}"})
        assert r.status_code in (404, 405)


# -- the CLI ---------------------------------------------------------------------


def test_mcp_token_is_printed_and_kept_private(world, monkeypatch):
    from typer.testing import CliRunner

    from fathom.cli.app import app as cli_app

    monkeypatch.setenv("FATHOM_HOME", str(world))
    r = CliRunner().invoke(cli_app, ["mcp", "token"])
    assert r.exit_code == 0, r.output
    token = r.output.strip()
    assert len(token) >= 32
    path = world / "mcp_token"
    assert path.read_text().strip() == token
    assert oct(path.stat().st_mode)[-3:] == "600"


def test_fathom_mcp_serves_over_stdio(world):
    import sys
    from pathlib import Path

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    fathom = Path(sys.executable).parent / "fathom"
    params = StdioServerParameters(
        command=str(fathom), args=["mcp"], env={"FATHOM_HOME": str(world), "PATH": ""}
    )

    async def go():
        async with (
            stdio_client(params) as (read, write),
            ClientSession(read, write) as s,
        ):
            await s.initialize()
            tools = [t.name for t in (await s.list_tools()).tools]
            res = await s.call_tool("list_pages", {"folder": "platforms"})
            return tools, res.content[0].text

    tools, text = anyio.run(go)
    assert "search_knowledge" in tools and "[[harbor]]" in text


# -- review fixes ------------------------------------------------------------------


def test_search_never_returns_raw_or_linked_files(world, tmp_path):
    vault = load_config(world).vault
    raw = vault / "raw" / "email" / "2026-12-01-salary.md"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_text("# Salary\n\nzebracorn salary figures\n", encoding="utf-8")
    outside = tmp_path / "diary.md"
    outside.write_text(
        "---\ntitle: Diary\n---\nzebracorn diary line\n", encoding="utf-8"
    )
    link = vault / "wiki" / "concepts" / "diary.md"
    link.symlink_to(outside)
    try:
        assert call(world, "search_knowledge", {"query": "zebracorn"}) == "No results."
        assert "diary" not in call(world, "list_pages", {"folder": "concepts"})
    finally:
        link.unlink()
        raw.unlink()


def test_a_secret_cut_at_a_snippet_edge_is_masked():
    from fathom.core.redaction import mask_cut_secrets

    secret = "abcdefghijklmnop"
    assert mask_cut_secrets("key abcdefgh", [secret]) == "key ***"
    assert mask_cut_secrets("ijklmnop rest", [secret]) == "*** rest"
    assert mask_cut_secrets("key abc", [secret]) == "key abc"  # too short to tell


def test_a_long_page_is_masked_before_it_is_cut(world):
    from fathom.core import mcp_server

    vault = load_config(world).vault
    page = vault / "wiki" / "concepts" / "long.md"
    head = "x" * (mcp_server.MAX_PAGE_CHARS - 40)
    page.write_text(head + SECRET + "y" * 100, encoding="utf-8")
    try:
        out = call(world, "read_page", {"page": "long"})
        assert SECRET[:10] not in out and out.endswith("… (truncated)")
    finally:
        page.unlink()


def test_resources_are_audited_with_the_client_name(world):
    call(world, "fathom://wiki/atlas", client="Resource Client")
    assert audit(world)[-1]["agent"] == "mcp-client:Resource Client"


def test_fixed_address_resources_are_audited_with_the_client_name(world):
    # the SDK gives these no Context: the server's middleware keeps the request
    call(world, "fathom://index", client="Index Client")
    assert audit(world)[-1]["agent"] == "mcp-client:Index Client"


def test_a_client_that_opens_with_the_handshake_is_named_too(world):
    async def go():
        server = build_server(world)
        try:
            info = Implementation(name="Older Client", version="1")
            async with Client(server, client_info=info, mode="legacy") as s:
                await s.call_tool("read_page", {"page": "atlas"})
                first = audit(world)[-1]["agent"]
                await s.read_resource("fathom://index")
                return first, audit(world)[-1]["agent"]
        finally:
            server.reader.close()

    assert anyio.run(go) == ("mcp-client:Older Client",) * 2


def test_a_broken_policy_refuses_calls_but_the_server_starts(world):
    policy = world / "approvals.yaml"
    saved = policy.read_text()
    try:
        policy.write_text("rules: [oops\n", encoding="utf-8")
        out = call(world, "read_page", {"page": "atlas"})
        assert out.startswith("Denied: Fathom's approval policy cannot be read")
        assert audit(world)[-1]["decision"] == "deny"
    finally:
        policy.write_text(saved, encoding="utf-8")


def test_config_changes_are_picked_up_without_a_restart(world, tmp_path):
    from fathom.core.mcp_server import _Reader

    reader = _Reader(world)
    first = reader.vault.root
    cfg = world / "config.yaml"
    saved = cfg.read_text()
    try:
        cfg.write_text(
            saved.replace(str(first), str(tmp_path / "other")), encoding="utf-8"
        )
        reader.refresh()
        assert reader.vault.root == (tmp_path / "other").resolve() or str(
            reader.vault.root
        ).endswith("other")
    finally:
        cfg.write_text(saved, encoding="utf-8")
        reader.close()


def test_activity_ignores_a_parent_repository(tmp_path):
    import subprocess

    from fathom.core.mcp_server import activity_text
    from fathom.core.vault import Vault

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(tmp_path),
            "-c",
            "user.name=x",
            "-c",
            "user.email=x@x",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "monorepo commit",
        ],
        check=True,
    )
    inner = tmp_path / "vault"
    inner.mkdir()
    out = activity_text(tmp_path / "home", Vault(inner), 7)
    assert "monorepo commit" not in out


def test_no_mcp_tool_changes_settings(world):
    """Fathom's own MCP server has no tool that reaches settings: its clients
    are agents too, and only the owner changes settings."""
    import re

    cfg = load_config(world).model_copy(
        update={"mcp_server": {"expose": ["read", "capture", "write"]}}
    )
    server = build_server(world, cfg)
    names = [t.name for t in server._tool_manager.list_tools()]
    server.reader.close()
    assert "add_decision" in names and "capture" in names
    settings_words = re.compile(
        r"setting|config|approval_rule|policy|secret|mcp_server|agent|routine|system|plugin|permission"
    )
    assert [n for n in names if settings_words.search(n)] == []
