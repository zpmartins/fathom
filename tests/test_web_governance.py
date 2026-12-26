"""Settings → Approvals and Systems (web API), and comment-keeping policy saves. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env  # noqa: F401

from fathom.core.policy import Rule, ToolCall, load_policy, policy_file_lock
from fathom.core.secrets import set_secret
from fathom.core.vault import Vault
from fathom.web.app import create_app

TOKEN = "test-token-123456"
SECRET = "sk-live-abcdef123456"


@pytest.fixture
def client(fathom_env):
    resets: list[int] = []
    web = create_app(fathom_env.home, TOKEN)
    with TestClient(web) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        c.resets = resets  # type: ignore[attr-defined]
        c.get("/api/settings/approvals")  # writes the shipped approvals.yaml
        yield c


def policy_text(env) -> str:
    return (env.home / "approvals.yaml").read_text(encoding="utf-8")


def comments(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if ln.strip().startswith("#")]


def test_read_rules_with_ids_locked_rules_and_sources(fathom_env, client):
    data = client.get("/api/settings/approvals").json()
    assert data["default"] == "ask" and data["error"] is None
    assert [r["id"] for r in data["rules"]] == list(range(1, len(data["rules"]) + 1))
    assert {"tool", "source", "agent", "when", "decision"} <= set(data["rules"][0])
    assert len(data["locked"]) == 5
    assert any("wiki/systems" in x["reason"] for x in data["locked"])
    assert any("Fathom's settings" in x["reason"] for x in data["locked"])
    assert data["sources"][:2] == ["builtin", "custom"]
    assert "orchestrator" in data["agents"]


def test_edit_add_remove_keeps_comments(fathom_env, client):
    env = fathom_env
    before = policy_text(env)
    data = client.get("/api/settings/approvals").json()
    rules = data["rules"]
    delete = next(r for r in rules if r["tool"] == "delete" and not r["when"])
    delete["decision"] = "deny"
    removed = rules.pop(
        next(i for i, r in enumerate(rules) if r["tool"] == "save_source")
    )
    rules.append(
        {"id": None, "source": "mcp:github", "tool": "*merge*", "decision": "deny"}
    )
    r = client.put(
        "/api/settings/approvals",
        json={"default": "ask", "rules": rules, "version": data["version"]},
    )
    assert r.status_code == 200, r.text
    after = policy_text(env)
    assert comments(after) == comments(before)
    assert "save_source" not in after and removed["tool"] == "save_source"
    policy = load_policy(env.home / "approvals.yaml")
    call = ToolCall(
        name="delete",
        source="builtin",
        agent="librarian",
        args={"path": "/vault/wiki/x.md"},
    )
    assert policy.decide(call).decision == "deny"
    merge = ToolCall(name="pr_merge", source="mcp:github", agent="x", args={})
    assert policy.decide(merge).decision == "deny"
    # the version moved on: an editor holding the old one is refused
    r = client.put(
        "/api/settings/approvals",
        json={"default": "allow", "rules": [], "version": data["version"]},
    )
    assert r.status_code == 409
    assert policy_text(env) == after


@pytest.mark.parametrize(
    ("rule", "message"),
    [
        ({"id": None, "decision": "allow"}, "at least one"),
        ({"id": None, "tool": "x", "when": "path ==", "decision": "allow"}, "rule"),
        ({"id": 999, "tool": "x", "decision": "allow"}, "reload"),
    ],
)
def test_invalid_rules_change_nothing(fathom_env, client, rule, message):
    before = policy_text(fathom_env)
    data = client.get("/api/settings/approvals").json()
    r = client.put(
        "/api/settings/approvals",
        json={
            "default": "ask",
            "rules": [*data["rules"], rule],
            "version": data["version"],
        },
    )
    assert r.status_code == 422, r.text
    assert message in r.json()["detail"]
    assert policy_text(fathom_env) == before


def test_explain_names_rule_and_locked_rules(fathom_env, client):
    r = client.post(
        "/api/settings/approvals/explain",
        json={"tool": "write_file", "args": {"path": "/vault/raw/x.md"}},
    ).json()
    assert r["decision"] == "deny" and r["locked"] is True
    r = client.post(
        "/api/settings/approvals/explain",
        json={"tool": "read_file", "args": {"path": "/vault/wiki/x.md"}},
    ).json()
    assert r["decision"] == "allow" and r["rule_index"] == 1
    r = client.post(
        "/api/settings/approvals/explain",
        json={"tool": "unknown", "source": "mcp:zz"},
    ).json()
    assert r["decision"] == "ask" and r["rule"] == "tool setting: not set"
    assert "no setting yet" in r["reason"]


def test_always_allow_save_keeps_comments(fathom_env, client):
    client.get("/api/settings/approvals")  # writes the shipped file
    path = fathom_env.home / "approvals.yaml"
    before = policy_text(fathom_env)
    with policy_file_lock(path):
        policy = load_policy(path)
        policy.set_rule(Rule(tool="delete", source="builtin", decision="allow"))
        policy.save(path)
    after = policy_text(fathom_env)
    assert comments(after) == comments(before)
    assert "{source: builtin, tool: delete, decision: ask}" not in after
    assert (
        load_policy(path)
        .decide(
            ToolCall(
                name="delete",
                source="builtin",
                agent="x",
                args={"path": "/vault/wiki/a.md"},
            )
        )
        .decision
        == "allow"
    )


def system(**over):
    return {
        "name": "crm",
        "url": "https://crm.corp.example.com",
        "kind": "api",
        "description": "Customer records.",
        "auth_env": "CRM_TOKEN",
    } | over


def test_add_api_system_asks_about_an_unset_secret_then_saves(fathom_env, client):
    env = fathom_env
    client.get("/api/settings/approvals")
    before = comments(policy_text(env))
    r = client.post("/api/settings/systems", json=system())
    assert r.status_code == 409 and "No secret is set" in r.json()["detail"]
    assert not (env.vault / "wiki/systems/crm.md").exists()
    r = client.post("/api/settings/systems", json=system(confirm_unset=True))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["rules_saved"] == 2
    row = next(s for s in out["systems"] if s["name"] == "crm")
    assert (row["auth_env"], row["auth_set"], row["kind"]) == (
        "CRM_TOKEN",
        False,
        "api",
    )
    text = (env.vault / "wiki/systems/crm.md").read_text()
    assert "auth: env:CRM_TOKEN" in text and "Customer records." in text
    assert "register system crm" in Vault(env.vault)._run("log", "-1", "--format=%s")
    assert comments(policy_text(env)) == before
    policy = load_policy(env.home / "approvals.yaml")
    get = ToolCall(
        "http_request", source="system:crm", agent="x", args={"method": "GET"}
    )
    assert policy.decide(get).decision == "allow"
    assert "system:crm" in client.get("/api/settings/approvals").json()["sources"]
    # again: refused, nothing changed
    r = client.post("/api/settings/systems", json=system(confirm_unset=True))
    assert r.status_code == 422 and "already exists" in r.json()["detail"]


def test_set_secret_needs_no_confirmation_and_rules_are_optional(fathom_env, client):
    set_secret(fathom_env.home, "CRM_TOKEN", SECRET)
    r = client.post("/api/settings/systems", json=system(save_rules=False))
    assert r.status_code == 200, r.text
    assert r.json()["rules_saved"] == 0
    assert (
        next(s for s in r.json()["systems"] if s["name"] == "crm")["auth_set"] is True
    )
    assert "system:crm" not in policy_text(fathom_env)


def test_pasted_key_is_refused_and_never_echoed(fathom_env, client):
    set_secret(fathom_env.home, "OTHER_TOKEN", SECRET)
    for body in (
        system(auth_env=SECRET),
        system(auth_env="AKIAABCDEFGHIJKLMNOP"),
        system(auth_env="OTHER", description=f"key {SECRET}", confirm_unset=True),
    ):
        r = client.post("/api/settings/systems", json=body)
        assert r.status_code == 422, r.text
        assert SECRET not in r.text and "AKIAABCDEFGHIJKLMNOP" not in r.text
    assert not (fathom_env.vault / "wiki/systems/crm.md").exists()


def test_web_and_mcp_systems(fathom_env, client):
    r = client.post(
        "/api/settings/systems",
        json=system(name="hr", kind="web", url="https://hr.example.com", auth_env=None),
    )
    assert r.status_code == 200, r.text
    assert r.json()["rules_saved"] == 3
    r = client.post(
        "/api/settings/systems",
        json=system(
            name="wiki2", kind="mcp", url="https://w.example.com", auth_env=None
        ),
    )
    assert r.status_code == 422 and "mcp_server" in r.json()["detail"]
    (fathom_env.vault / "wiki/systems/bad.md").write_text("---\nkind: x\n---\n")
    data = client.get("/api/settings/systems").json()
    assert [e["path"] for e in data["errors"]] == ["wiki/systems/bad.md"]


BLOCK = """default: ask
rules:
  # read stuff
  - tool: read_file
    decision: allow
  # never delete
  - tool: delete
    decision: deny
  # third
  - tool: z
    decision: ask
"""
FLOW = """default: ask
rules:
  # read stuff
  - {tool: read_file, decision: allow}
  # never delete
  - {tool: delete, decision: deny}
  # third
  - {tool: z, decision: ask}
"""


@pytest.mark.parametrize("text", [BLOCK, FLOW], ids=["block", "flow"])
@pytest.mark.parametrize("drop", [0, 1, 2])
def test_removing_a_rule_keeps_every_comment(fathom_env, client, text, drop):
    path = fathom_env.home / "approvals.yaml"
    path.write_text(text, encoding="utf-8")
    data = client.get("/api/settings/approvals").json()
    rules = [r for r in data["rules"] if r["id"] != drop + 1]
    r = client.put(
        "/api/settings/approvals",
        json={"default": "ask", "rules": rules, "version": data["version"]},
    )
    assert r.status_code == 200, r.text
    after = path.read_text(encoding="utf-8")
    assert comments(after) == ["# read stuff", "# never delete", "# third"]
    kept = [
        ln.strip()
        for ln in after.splitlines()
        if "read_file" in ln or "delete" in ln or "z" in ln.split()
    ]
    assert len(load_policy(path).rules) == 2 and kept
    # every comment still sits above a remaining rule or at the end, in order
    if drop == 0:
        assert after.index("# never delete") < after.index("tool: delete")


def test_always_save_after_a_removal_keeps_comments(fathom_env, client):
    path = fathom_env.home / "approvals.yaml"
    path.write_text(BLOCK, encoding="utf-8")
    with policy_file_lock(path):
        policy = load_policy(path)
        policy.rules = [r for r in policy.rules if r.tool != "read_file"]
        policy.save(path)
    text = path.read_text(encoding="utf-8")
    assert comments(text) == ["# read stuff", "# never delete", "# third"]
    assert text.index("# never delete") < text.index("tool: delete")


def test_an_empty_field_is_kept_on_save(fathom_env, client):
    path = fathom_env.home / "approvals.yaml"
    path.write_text('default: ask\nrules:\n  - {tool: x, agent: "", decision: deny}\n')
    with policy_file_lock(path):
        policy = load_policy(path)
        policy.set_rule(Rule(tool="y", source="builtin", decision="allow"))
        policy.save(path)
    call = ToolCall(name="x", source="builtin", agent="librarian", args={})
    assert load_policy(path).decide(call).decision == "ask"  # still never matches


def test_a_broken_file_is_reported_and_not_saved_over(fathom_env, client):
    path = fathom_env.home / "approvals.yaml"
    path.write_text(
        "default: ask\nrules:\n  - {tool: x, when: 'path ==', decision: deny}\n"
    )
    data = client.get("/api/settings/approvals")
    assert data.status_code == 200
    data = data.json()
    assert data["error"] and data["rules"] == []
    r = client.put(
        "/api/settings/approvals",
        json={"default": "ask", "rules": [], "version": data["version"]},
    )
    assert r.status_code == 422 and "does not load" in r.json()["detail"]
    assert "path ==" in path.read_text()
    # connecting a system still registers it, and says the rules were not saved
    r = client.post("/api/settings/systems", json=system(confirm_unset=True))
    assert r.status_code == 200, r.text
    assert r.json()["rules_saved"] == 0 and "not saved" in r.json()["note"]


def test_a_file_ruamel_refuses_gives_422(fathom_env, client):
    path = fathom_env.home / "approvals.yaml"
    path.write_text(
        "default: ask\nrules:\n  - tool: x\n    tool: y\n    decision: ask\n"
    )
    data = client.get("/api/settings/approvals").json()
    r = client.put(
        "/api/settings/approvals",
        json={"default": "deny", "rules": data["rules"], "version": data["version"]},
    )
    assert r.status_code == 422 and "by hand" in r.json()["detail"]


def test_explain_applies_the_system_page_floor(fathom_env, client):
    r = client.post(
        "/api/settings/approvals/explain",
        json={"tool": "write_file", "args": {"path": "/vault/wiki/systems/crm.md"}},
    ).json()
    assert r["decision"] == "deny" and r["locked"] is True
    assert "wiki/systems" in r["reason"]


def test_explain_applies_the_settings_guard(fathom_env, client):
    r = client.post(
        "/api/settings/approvals/explain",
        json={
            "tool": "read_file",
            "args": {"path": str(fathom_env.home / "approvals.yaml")},
        },
    ).json()
    assert r["decision"] == "deny" and r["locked"] is True
    assert "Fathom's settings" in r["reason"]
    r = client.post(
        "/api/settings/approvals/explain",
        json={
            "tool": "navigate_page",
            "source": "mcp:chrome-devtools",
            "args": {"url": "http://127.0.0.1:8765/api/settings/mcp"},
        },
    ).json()
    assert r["decision"] == "deny" and "web server" in r["reason"]
