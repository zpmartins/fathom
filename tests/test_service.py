"""The login service (``fathom service``): files written, commands run."""

from __future__ import annotations

import plistlib

import pytest
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import dummy, service
from fathom.core.vault import Vault

runner = CliRunner()


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A fake launchctl/systemctl and a fake user home; returns the calls."""
    monkeypatch.setenv(dummy.ENV, "0")
    user = tmp_path / "user"
    user.mkdir()
    monkeypatch.setattr(service.Path, "home", classmethod(lambda cls: user))
    calls: list[list[str]] = []
    answers: dict[str, tuple[int, str]] = {}

    def run(argv):
        calls.append(argv)
        for key, answer in answers.items():
            if key in " ".join(argv):
                return answer
        return 0, ""

    monkeypatch.setattr(service, "RUN", run)
    monkeypatch.setattr(service, "SLEEP", lambda _s: None)
    h = tmp_path / "home"
    h.mkdir(mode=0o700)
    vault = tmp_path / "vault"
    Vault(vault).init()
    (h / "config.yaml").write_text(
        f"vault: {vault}\nmodels: {{}}\nweb:\n  port: 8899\n", encoding="utf-8"
    )
    monkeypatch.setenv("FATHOM_HOME", str(h))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-never-in-the-file")
    return calls, answers, h, user


def spec(home, **kw):
    s = service.Spec(home, "127.0.0.1", 8765, python="/venv/bin/python", **kw)
    s.env = {"PATH": "/opt/homebrew/bin:/usr/bin", "ANTHROPIC_API_KEY": "sk-x"}
    return s


def test_plist_runs_this_python_with_the_shell_path(tmp_path):
    data = plistlib.loads(service.render("launchd", spec(tmp_path)).encode())
    assert data["Label"] == service.LABEL
    assert data["ProgramArguments"] == [
        "/venv/bin/python", "-m", "fathom", "serve",
        "--host", "127.0.0.1", "--port", "8765",
    ]
    env = data["EnvironmentVariables"]
    assert env["PATH"] == "/opt/homebrew/bin:/usr/bin"
    assert env["FATHOM_HOME"] == str(tmp_path)
    assert "ANTHROPIC_API_KEY" not in env  # keys stay in <home>/.env
    assert data["RunAtLoad"] is True
    assert data["KeepAlive"] == {"SuccessfulExit": False}
    assert data["StandardOutPath"] == str(tmp_path / "logs" / "serve.log")


def test_dummy_service_passes_the_flag(tmp_path):
    data = plistlib.loads(service.render("launchd", spec(tmp_path, dummy=True)).encode())
    assert data["ProgramArguments"][-1] == "--dummy"


def test_systemd_unit_quotes_and_keeps_keys_out(tmp_path):
    s = spec(tmp_path / "my home")
    s.env["PATH"] = '/a "b"/bin:/usr/bin'
    unit = service.render("systemd", s)
    assert "ExecStart=/venv/bin/python -m fathom serve --host 127.0.0.1" in unit
    assert f"WorkingDirectory={tmp_path}/my home\n" in unit  # systemd takes no quotes here
    assert 'Environment="PATH=/a \\"b\\"/bin:/usr/bin"' in unit
    assert "sk-x" not in unit
    assert "Restart=on-failure" in unit


def test_install_on_macos_writes_and_bootstraps(fake):
    calls, _, home, user = fake
    path, done = service.install(spec(home), "launchd")
    assert path == user / "Library" / "LaunchAgents" / f"{service.LABEL}.plist"
    assert path.is_file()
    assert (home / "logs").is_dir()
    assert calls[0][:2] == ["launchctl", "bootout"]  # an older copy first
    assert calls[1][:2] == ["launchctl", "bootstrap"]
    assert calls[1][-1] == str(path)
    assert len(done) == 2


def test_install_reports_launchctl_refusal(fake):
    _, answers, home, _ = fake
    answers["bootstrap"] = (5, "Bootstrap failed: 5: Input/output error")
    with pytest.raises(RuntimeError, match="Input/output error"):
        service.install(spec(home), "launchd")


def test_install_on_macos_retries_while_the_old_copy_stops(fake, monkeypatch):
    calls, _, home, _ = fake
    answers = iter([(0, ""), (5, "Input/output error"), (0, "")])
    monkeypatch.setattr(service, "RUN", lambda argv: calls.append(argv) or next(answers))
    service.install(spec(home), "launchd")
    assert [c[1] for c in calls] == ["bootout", "bootstrap", "bootstrap"]


def test_install_on_linux_enables_the_user_unit(fake):
    calls, _, home, user = fake
    path, _ = service.install(spec(home), "systemd")
    assert path == user / ".config" / "systemd" / "user" / service.UNIT
    assert ["systemctl", "--user", "enable", "--now", service.UNIT] in calls


def test_status_reads_launchctl(fake):
    _, answers, home, _ = fake
    assert service.status("launchd").installed is False
    service.install(spec(home), "launchd")
    answers["print"] = (0, "com.fathom.serve = {\n\tstate = running\n}")
    s = service.status("launchd")
    assert (s.installed, s.running, s.detail) == (True, True, "running")
    answers["print"] = (0, "state = not running")
    assert service.status("launchd").detail == "loaded, not running"
    answers["print"] = (113, "Could not find service")
    assert service.status("launchd").detail == "not loaded"


def test_uninstall_stops_and_removes(fake):
    calls, _, home, _ = fake
    path, _ = service.install(spec(home), "launchd")
    done = service.uninstall("launchd")
    assert not path.exists()
    assert calls[-1][:2] == ["launchctl", "bootout"]
    assert any("removed" in d for d in done)
    assert service.uninstall("launchd") == ["stopped com.fathom.serve"]  # no file left


def test_tail_reads_the_end_of_the_log(tmp_path):
    log = service.log_file(tmp_path)
    log.parent.mkdir()
    log.write_text("\n".join(f"line {i}" for i in range(100)))
    assert service.tail(tmp_path, 3) == ["line 97", "line 98", "line 99"]
    assert service.tail(tmp_path / "none") == []


def test_cli_install_uses_config_port(fake, monkeypatch):
    _, _, _, user = fake
    monkeypatch.setattr(service, "kind", lambda: "launchd")
    out = runner.invoke(app, ["service", "install", "--dummy"])
    assert out.exit_code == 0, out.output
    assert "Fathom now runs at login: http://127.0.0.1:8899/" in out.output
    plist = user / "Library" / "LaunchAgents" / f"{service.LABEL}.plist"
    data = plistlib.loads(plist.read_bytes())
    assert data["ProgramArguments"][-3:] == ["--port", "8899", "--dummy"]
    assert "sk-never-in-the-file" not in plist.read_text()


def test_cli_print_changes_nothing(fake, monkeypatch):
    calls, _, _, user = fake
    monkeypatch.setattr(service, "kind", lambda: "systemd")
    out = runner.invoke(app, ["service", "install", "--print", "--dummy"])
    assert out.exit_code == 0, out.output
    assert out.output.startswith("[Unit]")
    assert calls == []
    assert not (user / ".config").exists()


def test_cli_status_and_unsupported(fake, monkeypatch):
    monkeypatch.setattr(service, "kind", lambda: "launchd")
    out = runner.invoke(app, ["service", "status"])
    assert out.exit_code == 1
    assert "Not installed" in out.output
    monkeypatch.setattr(service, "kind", lambda: None)
    out = runner.invoke(app, ["service", "install", "--dummy"])
    assert out.exit_code == 1
    assert "macOS (launchd) or Linux (systemd)" in out.output


def test_doctor_shows_the_login_service(fake, monkeypatch):
    from fathom.core import doctor

    _, answers, home, _ = fake
    monkeypatch.delenv("FATHOM_VAULT", raising=False)
    monkeypatch.setattr(service, "kind", lambda: "launchd")
    c = doctor._service_check()
    assert c.status == "info"
    assert "service install" in c.fix
    service.install(spec(home), "launchd")
    answers["print"] = (0, "state = running")
    assert doctor._service_check().status == "ok"
    answers["print"] = (0, "state = not running")
    c = doctor._service_check()
    assert c.status == "warn"
    assert "service logs" in c.fix


def test_systemd_paths_escape_percent_signs(tmp_path):
    unit = service.render("systemd", spec(tmp_path / "100% home"))
    assert f"WorkingDirectory={tmp_path}/100%% home\n" in unit
    assert "append:" in unit and "100%% home" in unit.split("StandardOutput=")[1]
