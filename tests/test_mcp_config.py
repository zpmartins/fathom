import json

import pytest

from fathom.core.config import ConfigError, check_config, load_config
from fathom.core.mcp_config import (
    expand_secrets,
    load_mcp_config,
    redact_secrets,
    referenced_secret_names,
)
from fathom.core.secrets import Secrets, set_secret


def _write(home, data):
    (home / "mcp.json").write_text(data if isinstance(data, str) else json.dumps(data))


def test_load_standard_shape(tmp_path):
    _write(
        tmp_path,
        {
            "mcpServers": {
                "mail": {
                    "command": "uvx",
                    "args": ["mail-mcp"],
                    "env": {"T": "${TOK}"},
                },
                "off": {"command": "x", "disabled": True},
            }
        },
    )
    servers = load_mcp_config(tmp_path)
    assert list(servers) == ["mail"]
    assert servers["mail"].transport == "stdio" and servers["mail"].args == ["mail-mcp"]
    assert load_config(tmp_path).mcp_timeout_s == 60


def test_transport_inferred_from_url(tmp_path):
    _write(tmp_path, {"mcpServers": {"hr": {"url": "https://x.example/mcp"}}})
    assert load_mcp_config(tmp_path)["hr"].transport == "streamable_http"


def test_bad_json_reports_line(tmp_path):
    _write(tmp_path, '{\n  "mcpServers": {\n    "a": {,}\n  }\n}')
    with pytest.raises(ConfigError) as ei:
        load_mcp_config(tmp_path)
    assert ei.value.file.name == "mcp.json" and ei.value.line == 3


def test_unknown_field_reports_server_line(tmp_path):
    _write(
        tmp_path,
        '{\n  "mcpServers": {\n    "ok": {"command": "a"},\n'
        '    "bad": {"command": "b", "bogus": 1}\n  }\n}',
    )
    with pytest.raises(ConfigError) as ei:
        load_mcp_config(tmp_path)
    assert ei.value.line == 4 and "bogus" in ei.value.message


def test_bad_name_and_missing_command(tmp_path):
    _write(tmp_path, {"mcpServers": {"Bad_Name": {"command": "a"}}})
    with pytest.raises(ConfigError):
        load_mcp_config(tmp_path)
    _write(tmp_path, {"mcpServers": {"a": {}}})
    with pytest.raises(ConfigError, match="command"):
        load_mcp_config(tmp_path)


def test_expand_secrets_and_missing_secret_message(tmp_path):
    set_secret(tmp_path, "TOK", "s3cret-value")
    _write(
        tmp_path,
        {
            "mcpServers": {
                "a": {"command": "c", "args": ["--t=${TOK}"], "env": {"K": "${TOK}"}},
                "b": {
                    "url": "https://h/mcp",
                    "headers": {"Authorization": "Bearer ${TOK}"},
                },
                "c": {"command": "c", "env": {"K": "${NOPE}"}},
            }
        },
    )
    servers = load_mcp_config(tmp_path)
    secrets = Secrets(tmp_path)
    a = expand_secrets(servers["a"], secrets)
    assert a["args"] == ["--t=s3cret-value"] and a["env"] == {"K": "s3cret-value"}
    assert a["transport"] == "stdio" and a["command"] == "c"
    b = expand_secrets(servers["b"], secrets)
    assert b["headers"] == {"Authorization": "Bearer s3cret-value"}
    assert b["transport"] == "streamable_http" and b["url"] == "https://h/mcp"
    with pytest.raises(KeyError) as ei:
        expand_secrets(servers["c"], secrets)
    assert ei.value.args[0] == "secret NOPE is not set (fathom secret set NOPE)"


def test_redact_secrets_replaces_values_only_when_long_enough(tmp_path):
    set_secret(tmp_path, "LONG", "abcdef123")
    set_secret(tmp_path, "SHORT", "abc")
    secrets = Secrets(tmp_path)
    assert redact_secrets("t=abcdef123 s=abc", secrets) == "t=*** s=abc"
    assert redact_secrets("nothing", Secrets(tmp_path / "none")) == "nothing"


def test_config_check_includes_mcp_json(tmp_path):
    assert check_config(tmp_path) == [] or all(
        e.file.name != "mcp.json" for e in check_config(tmp_path)
    )
    assert (tmp_path / "mcp.json").exists()
    _write(tmp_path, '{"mcpServers": {"a": {"nope": 1, "command": "x"}}}')
    errs = [e for e in check_config(tmp_path) if e.file.name == "mcp.json"]
    assert errs and errs[0].line == 1


def test_redact_secret_set_only_in_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("ENV_ONLY_TOK", "envvalue-123")
    _write(
        tmp_path,
        {
            "mcpServers": {
                "a": {
                    "command": "c",
                    "env": {"K": "${ENV_ONLY_TOK}"},
                    "args": ["${X_Y}"],
                }
            }
        },
    )
    servers = load_mcp_config(tmp_path)
    names = referenced_secret_names(servers)
    assert names == {"ENV_ONLY_TOK", "X_Y"}
    secrets = Secrets(tmp_path)
    assert redact_secrets("echo envvalue-123", secrets) == "echo envvalue-123"
    assert redact_secrets("echo envvalue-123", secrets, names) == "echo ***"


def test_key_line_ignores_nested_same_name_key(tmp_path):
    _write(
        tmp_path,
        '{\n  "mcpServers": {\n    "first": {"command": "a", "env": {"dup": "1"}},\n'
        '    "dup": {"command": "b", "bogus": 1}\n  }\n}',
    )
    with pytest.raises(ConfigError) as ei:
        load_mcp_config(tmp_path)
    assert ei.value.line == 4
