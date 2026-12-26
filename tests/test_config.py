from pathlib import Path

from fathom.core.config import ConfigError, check_config, fathom_home, load_config


def test_defaults_created(tmp_path):
    cfg = load_config(tmp_path)
    assert (tmp_path / "config.yaml").exists()
    assert cfg.models["main"].provider == "openai-compatible"
    assert cfg.orchestrator.model == "main"


def test_unknown_model_ref_is_error(tmp_path):
    (tmp_path / "config.yaml").write_text(
        "vault: ~/K\nmodels:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: nope\n"
    )
    errs = check_config(tmp_path)
    assert errs and errs[0].file.name == "config.yaml" and "nope" in errs[0].message
    assert errs[0].line == 5
    assert str(errs[0]).startswith("config.yaml:5: ")


def test_error_reports_line(tmp_path):
    (tmp_path / "config.yaml").write_text(
        'vault: ~/K\nweb:\n  host: 127.0.0.1\n  port: "abc"\n'
    )
    assert check_config(tmp_path)[0].line == 4


def test_load_config_raises_first_error(tmp_path):
    (tmp_path / "config.yaml").write_text('web:\n  port: "abc"\n')
    try:
        load_config(tmp_path)
    except ConfigError as e:
        assert e.line == 2 and e.file.name == "config.yaml"
    else:
        raise AssertionError("expected ConfigError")


def test_fathom_home_env(monkeypatch, tmp_path):
    monkeypatch.setenv("FATHOM_HOME", str(tmp_path))
    assert fathom_home() == tmp_path


def test_fathom_home_default_is_dot_fathom(monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.delenv("FATHOM_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert fathom_home() == Path.home() / ".fathom"
    assert fathom_home() == tmp_path / ".fathom"


def test_vault_tilde_expanded(tmp_path):
    (tmp_path / "config.yaml").write_text(
        "vault: ~/K\nmodels:\n  main: {provider: anthropic, model: x}\n"
    )
    assert load_config(tmp_path).vault == Path.home() / "K"


def test_default_agents_dirs_resolve_against_home(tmp_path):
    from fathom.core.factory import agent_search_path

    cfg = load_config(tmp_path)
    assert cfg.orchestrator.agents_dirs == [Path("agents")]  # built-ins implicit
    assert agent_search_path(cfg, tmp_path)[1:] == [tmp_path / "agents"]


MODELS = "models:\n  main: {provider: anthropic, model: x}\n"


def test_default_vault_expanded(tmp_path):
    (tmp_path / "config.yaml").write_text(MODELS)
    assert load_config(tmp_path).vault == Path.home() / "Knowledge"


def test_invalid_yaml_reports_line(tmp_path):
    (tmp_path / "config.yaml").write_text("vault: ~/K\nmodels: [unclosed\nweb: x\n")
    errs = check_config(tmp_path)
    assert len(errs) == 1 and errs[0].line is not None and errs[0].line >= 2
    assert "invalid YAML" in errs[0].message


def test_empty_file_is_error(tmp_path):
    (tmp_path / "config.yaml").write_text("")
    errs = check_config(tmp_path)
    assert errs and errs[0].file.name == "config.yaml"


def test_non_mapping_root_is_error(tmp_path):
    (tmp_path / "config.yaml").write_text("- a\n- b\n")
    errs = check_config(tmp_path)
    assert errs and errs[0].line == 1 and "mapping" in errs[0].message


def test_list_item_error_maps_to_item_line(tmp_path):
    (tmp_path / "config.yaml").write_text(
        MODELS + "orchestrator:\n  agents_dirs:\n    - ./ok\n    - [bad]\n"
    )
    errs = check_config(tmp_path)
    assert errs and errs[0].line == 6


def test_search_cfg_defaults_and_rejects_typos(tmp_path):
    cfg = load_config(tmp_path)
    assert cfg.search.embedding_profile == "embedding"
    assert cfg.search.chunk_chars == 2000
    (tmp_path / "config.yaml").write_text(
        "vault: ~/K\nsearch:\n  embedding_profle: x\n"
    )
    errs = check_config(tmp_path)
    assert errs and errs[0].line == 3


def test_fathom_vault_env_overrides_config(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").write_text(
        "vault: ~/Knowledge\nmodels:\n  main: {provider: anthropic, model: x}\n"
    )
    monkeypatch.setenv("FATHOM_VAULT", "/vault")
    assert load_config(tmp_path).vault == Path("/vault")


def test_empty_fathom_vault_ignored(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").write_text(
        "vault: ~/Knowledge\nmodels:\n  main: {provider: anthropic, model: x}\n"
    )
    monkeypatch.setenv("FATHOM_VAULT", "")
    assert load_config(tmp_path).vault == Path("~/Knowledge").expanduser()
