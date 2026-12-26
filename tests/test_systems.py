"""Corporate system pages, system_check and `fathom systems` (Task 8). Offline."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core.policy import Policy, ToolCall, load_policy
from fathom.core.secrets import Secrets
from fathom.core.systems import load_systems, system_check
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault

runner = CliRunner()

PAGE = """---
type: system
kind: api
base_url: https://crm.corp.example.com
auth: env:CRM_TOKEN
---
# CRM

Customer records.
"""


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "vault")
    v.init()
    (v.root / "wiki/systems").mkdir(parents=True, exist_ok=True)
    return v


def write(vault, name, text):
    (vault.root / "wiki/systems" / f"{name}.md").write_text(text, encoding="utf-8")


def test_valid_page_loads_with_defaults(vault):
    write(vault, "crm", PAGE)
    systems, errors = load_systems(vault)
    assert errors == []
    s = systems["crm"]
    assert s.name == "crm" and s.kind == "api" and s.auth_env == "CRM_TOKEN"
    assert s.hosts == ["crm.corp.example.com"]
    assert s.methods == ["GET"] and s.paths == [] and s.safe_actions == []
    assert (s.max_requests, s.max_pages) == (20, 10)
    assert (s.explore_mode, s.over_limit) == ("read-only", "ask")
    assert (s.auth_header, s.auth_scheme) == ("Authorization", "Bearer")


def test_invalid_page_reported_not_raised(vault):
    write(vault, "crm", PAGE)
    write(vault, "bad", "---\nkind: ftp\nbase_url: nope\n---\n")
    write(vault, "nofm", "# nothing\n")
    write(vault, "mcpsys", "---\nkind: mcp\nbase_url: https://x.example.com\n---\n")
    write(vault, "paths", PAGE.replace("auth:", "paths: [admin]\nauth:"))
    systems, errors = load_systems(vault)
    assert set(systems) == {"crm"}
    assert {p.stem for p, _ in errors} == {"bad", "nofm", "mcpsys", "paths"}
    msgs = {p.stem: m for p, m in errors}
    assert "mcp_server" in msgs["mcpsys"] and "+ or -" in msgs["paths"]


def test_inline_secret_rejected(vault):
    token = "sk-abc123def456"
    write(vault, "crm", PAGE.replace("env:CRM_TOKEN", token))
    systems, errors = load_systems(vault)
    assert systems == {}
    assert "auth must be env:NAME" in errors[0][1]
    assert token not in errors[0][1]


def test_system_check_detects_leaked_value(vault, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / ".env").write_text("CRM_TOKEN=s3cretvalue\n", encoding="utf-8")
    write(vault, "crm", PAGE + "\nToken is s3cretvalue.\n")
    secrets = Secrets(home)
    problems = system_check(vault, "crm", secrets)
    assert any("contains the value of CRM_TOKEN" in p for p in problems)
    assert all("s3cretvalue" not in p for p in problems)
    tool = make_core_tools(vault, secrets=secrets)["system_check"]
    out = tool.invoke({"name": "crm"})
    assert "CRM_TOKEN" in out and "s3cretvalue" not in out


def test_system_check_ok_and_missing_secret(vault, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.delenv("CRM_TOKEN", raising=False)
    write(vault, "crm", PAGE)
    tools = make_core_tools(vault, secrets=Secrets(home))
    assert "CRM_TOKEN is not set" in tools["system_check"].invoke({"name": "crm"})
    (home / ".env").write_text("CRM_TOKEN=s3cretvalue\n", encoding="utf-8")
    assert tools["system_check"].invoke({"name": "crm"}) == "OK."
    listing = tools["list_systems"].invoke({})
    assert "crm: api" in listing and "CRM_TOKEN (set)" in listing
    assert "s3cretvalue" not in listing
    assert "no system page" in tools["system_check"].invoke({"name": "nope"})


def test_systems_tools_allowed_by_default_policy():
    from fathom.core.policy import load_default_policy

    policy = load_default_policy()
    for name in ("system_check", "list_systems"):
        v = policy.decide(ToolCall(name=name, source="builtin", agent="a", args={}))
        assert v.decision == "allow"


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    vault = tmp_path / "vault"
    home.mkdir()
    (home / "config.yaml").write_text(
        f"vault: {vault}\n"
        "models:\n  main: {provider: anthropic, model: x, api_key_env: ANTHROPIC_KEY}\n"
        "orchestrator:\n  model: main\n  agents_dirs: []\n",
        encoding="utf-8",
    )
    Vault(vault).init()
    monkeypatch.setenv("FATHOM_HOME", str(home))
    return SimpleNamespace(home=home, vault=vault)


def test_cli_systems_add_writes_page_and_rules(env):
    r = runner.invoke(
        app,
        ["systems", "add"],
        # CRM_TOKEN is not set yet: the owner confirms it is a variable name.
        input="crm\nhttps://crm.corp.example.com\napi\nCustomer records.\nCRM_TOKEN\ny\ny\n",
    )
    assert r.exit_code == 0, r.output
    assert "No secret is set under that name yet" in r.output
    page = env.vault / "wiki/systems/crm.md"
    text = page.read_text(encoding="utf-8")
    assert "auth: env:CRM_TOKEN" in text and "Customer records." in text
    systems, errors = load_systems(Vault(env.vault))
    assert errors == [] and systems["crm"].max_requests == 20
    assert "fathom: register system crm" in Vault(env.vault)._run(
        "log", "-1", "--format=%s"
    )
    assert "http_request" in r.output
    policy = load_policy(env.home / "approvals.yaml")
    get = ToolCall(
        name="http_request",
        source="system:crm",
        agent="corp-systems",
        args={"method": "GET"},
    )
    post = ToolCall(
        name="http_request",
        source="system:crm",
        agent="corp-systems",
        args={"method": "POST"},
    )
    assert isinstance(policy, Policy)
    assert policy.decide(get).decision == "allow"
    assert policy.decide(post).decision == "ask"
    listed = runner.invoke(app, ["systems", "list"])
    assert listed.exit_code == 0 and "crm" in listed.output
    assert "CRM_TOKEN" in listed.output and "not set" in listed.output


def test_cli_systems_add_refuses_token_as_auth(env):
    token = "sk-live-abcdef123456"
    r = runner.invoke(
        app,
        ["systems", "add"],
        input=f"crm\nhttps://crm.corp.example.com\napi\nCustomer records.\n{token}\n",
    )
    assert r.exit_code != 0
    assert "fathom secret set" in r.output
    assert token not in r.output
    assert not (env.vault / "wiki/systems/crm.md").exists()
    log = Vault(env.vault)._run("log", "--format=%s")
    assert "register system" not in log


def test_cli_systems_list_shows_invalid_pages(env):
    (env.vault / "wiki/systems").mkdir(parents=True, exist_ok=True)
    (env.vault / "wiki/systems/bad.md").write_text("---\nkind: x\n---\n")
    r = runner.invoke(app, ["systems", "list"])
    assert r.exit_code == 0 and "bad.md" in r.output


def test_corp_systems_agent_binds_systems_tools(vault):
    from fathom.core.registry import builtin_agents_dir, discover_agents, resolve_tools

    spec = next(
        a
        for a in discover_agents([builtin_agents_dir()]).agents
        if a.name == "corp-systems"
    )
    assert spec.tools == ["files", "search", "save_source", "systems", "system:*"]
    names = {t.name for t in resolve_tools(spec, make_core_tools(vault))}
    assert {"system_check", "list_systems", "save_source"} <= names
    assert json.dumps(names, default=list)


# -- final review I5: leak scan for systems add and system_check -------------

LEAK = "s3cr3t-crm-value-77"


def _add(input: str):
    return runner.invoke(app, ["systems", "add"], input=input)


def _nothing_registered(env, r, *values: str) -> None:
    """Refused, nothing written or committed, and Fathom's own message never
    echoes the value (CliRunner echoes the typed input itself)."""
    assert r.exit_code != 0
    message = r.output[r.output.rindex("error:") :]
    for v in values:
        assert v not in message
    assert not (env.vault / "wiki/systems/crm.md").exists()
    log = Vault(env.vault)._run("log", "--format=%s")
    assert "register system" not in log


def test_cli_systems_add_refuses_secret_in_description(env):
    (env.home / ".env").write_text(f"CRM_TOKEN={LEAK}\n", encoding="utf-8")
    r = _add(
        f"crm\nhttps://crm.corp.example.com\napi\nToken is {LEAK}.\nCRM_TOKEN\ny\n"
    )
    _nothing_registered(env, r, LEAK)
    assert "CRM_TOKEN" in r.output


def test_cli_systems_add_refuses_secret_in_base_url(env, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_KEY", LEAK)  # the model key, environment only
    r = _add(
        f"crm\nhttps://crm.corp.example.com/?key={LEAK}\napi\nRecords.\nOTHER_TOKEN\ny\ny\n"
    )
    _nothing_registered(env, r, LEAK)
    assert "ANTHROPIC_KEY" in r.output


@pytest.mark.parametrize("pasted", ["AKIAIOSFODNN7EXAMPLE", "ASIA1234567890ABCDEF"])
def test_cli_systems_add_refuses_pasted_aws_key_id(env, pasted):
    r = _add(f"crm\nhttps://crm.corp.example.com\napi\nRecords.\n{pasted}\ny\ny\n")
    _nothing_registered(env, r, pasted)
    assert "fathom secret set" in r.output


def test_cli_systems_add_refuses_a_known_secret_value_as_name(env):
    value = "ZXCVBNMASDFGH_QWERTY"
    (env.home / ".env").write_text(f"CRM_TOKEN={value}\n", encoding="utf-8")
    r = _add(f"crm\nhttps://crm.corp.example.com\napi\nRecords.\n{value}\ny\ny\n")
    _nothing_registered(env, r, value)


def test_cli_systems_add_unset_name_needs_confirmation(env, monkeypatch):
    monkeypatch.delenv("CRM_TOKEN", raising=False)
    r = _add("crm\nhttps://crm.corp.example.com\napi\nRecords.\nCRM_TOKEN\nn\n")
    _nothing_registered(env, r)
    assert "fathom secret set" in r.output


def test_cli_systems_add_set_name_needs_no_confirmation(env):
    (env.home / ".env").write_text(f"CRM_TOKEN={LEAK}\n", encoding="utf-8")
    r = _add("crm\nhttps://crm.corp.example.com\napi\nRecords.\nCRM_TOKEN\nn\n")
    assert r.exit_code == 0, r.output
    assert LEAK not in r.output
    text = (env.vault / "wiki/systems/crm.md").read_text(encoding="utf-8")
    assert "auth: env:CRM_TOKEN" in text and LEAK not in text


def test_system_check_finds_environment_only_secrets(vault, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    hr_value = "hr-env-only-token-123"
    model_value = "sk-model-env-only-456"
    monkeypatch.setenv("HR_TOKEN", hr_value)
    monkeypatch.setenv("MY_MODEL_KEY", model_value)
    write(vault, "hr", PAGE.replace("CRM_TOKEN", "HR_TOKEN").replace("crm.", "hr."))
    write(vault, "crm", PAGE + f"\nHR uses {hr_value}; model {model_value}.\n")
    secrets = Secrets(home)
    problems = system_check(vault, "crm", secrets, ["MY_MODEL_KEY"])
    assert any("contains the value of HR_TOKEN" in p for p in problems)
    assert any("contains the value of MY_MODEL_KEY" in p for p in problems)
    assert all(hr_value not in p and model_value not in p for p in problems)
    tool = make_core_tools(vault, secrets=secrets, secret_names=["MY_MODEL_KEY"])
    out = tool["system_check"].invoke({"name": "crm"})
    assert "HR_TOKEN" in out and "MY_MODEL_KEY" in out
    assert hr_value not in out and model_value not in out
