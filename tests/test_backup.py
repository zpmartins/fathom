"""Vault backup to a git remote: a local bare repo stands in for the remote. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import json
import subprocess

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import backup, notify
from fathom.core.config import BackupCfg, ConfigError, load_config
from fathom.core.scheduler import build_scheduler
from fathom.core.secrets import set_secret
from fathom.web.app import create_app

runner = CliRunner()
TOKEN = "test-token-123456"
SECRET = "ghp_s3cr3tvalue98765"


def git(*args: str, cwd=None) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    ).stdout.strip()


@pytest.fixture
def remote(tmp_path):
    path = tmp_path / "remote.git"
    git("init", "--bare", "-q", str(path))
    return path


def set_backup(env, text: str) -> None:
    cfg = env.home / "config.yaml"
    cfg.write_text(cfg.read_text() + "backup:\n" + text, encoding="utf-8")


def seed(env) -> None:
    page = env.vault / "wiki/concepts/tides.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("# Tides\n", encoding="utf-8")


def test_backup_commits_own_edits_and_pushes(fathom_env, remote):
    env = fathom_env
    set_backup(env, f"  remote: {remote}\n")
    seed(env)
    result = backup.run_backup(env.home)
    assert result.ok and result.detail.startswith("pushed ")
    head = git("rev-parse", "HEAD", cwd=env.vault)
    assert result.commit == head
    assert git("rev-parse", "refs/heads/main", cwd=remote) == head
    assert "wiki/concepts/tides.md" in git(
        "ls-tree", "-r", "--name-only", "main", cwd=remote
    )
    # nothing new: still fine, and said so
    again = backup.run_backup(env.home)
    assert again.ok and "up to date" in again.detail
    rows = backup.history(env.home)
    assert [r["ok"] for r in rows] == [True, True]
    assert "up to date" in rows[0]["detail"]  # newest first
    # nothing was added to the vault's own git config
    assert "remote" not in (env.vault / ".git/config").read_text()


def test_backup_never_force_pushes(fathom_env, remote, tmp_path):
    env = fathom_env
    set_backup(env, f"  remote: {remote}\n  branch: notes\n")
    backup.run_backup(env.home)
    # someone else adds a commit on the remote branch
    other = tmp_path / "other"
    git("clone", "-q", "-b", "notes", str(remote), str(other))
    (other / "x.md").write_text("x\n")
    git("add", "x.md", cwd=other)
    git("-c", "user.name=o", "-c", "user.email=o@x", "commit", "-qm", "x", cwd=other)
    git("push", "-q", "origin", "notes", cwd=other)
    theirs = git("rev-parse", "notes", cwd=remote)
    seed(env)
    with pytest.raises(backup.BackupError, match="never force-pushes"):
        backup.run_backup(env.home)
    assert git("rev-parse", "notes", cwd=remote) == theirs
    assert backup.history(env.home)[0]["ok"] is False


def test_no_remote_and_missing_token(fathom_env, remote):
    env = fathom_env
    with pytest.raises(backup.BackupError, match="no backup remote"):
        backup.run_backup(env.home)
    set_backup(
        env, "  remote: https://example.invalid/me/v.git\n  auth_env: FT_BACKUP_TOKEN\n"
    )
    with pytest.raises(backup.BackupError, match="FT_BACKUP_TOKEN is not set"):
        backup.run_backup(env.home)


def test_token_reaches_git_only_through_askpass(fathom_env, monkeypatch):
    env = fathom_env
    set_backup(
        env, "  remote: https://example.invalid/me/v.git\n  auth_env: FT_BACKUP_TOKEN\n"
    )
    set_secret(env.home, "FT_BACKUP_TOKEN", SECRET)
    seen: dict = {}
    real_run = subprocess.run

    def fake_run(cmd, **kw):
        if "push" not in cmd:
            return real_run(cmd, **kw)
        seen["cmd"] = cmd
        askpass = kw["env"]["GIT_ASKPASS"]
        seen["askpass"] = askpass
        seen["user"] = real_run(
            [askpass, "Username for 'https://example.invalid': "],
            env=kw["env"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        seen["pass"] = real_run(
            [askpass, "Password for 'https://x@example.invalid': "],
            env=kw["env"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        seen["prompt"] = kw["env"]["GIT_TERMINAL_PROMPT"]
        return subprocess.CompletedProcess(
            cmd, 128, "", f"fatal: auth failed for https://x:{SECRET}@example.invalid\n"
        )

    monkeypatch.setattr(backup.subprocess, "run", fake_run)
    with pytest.raises(backup.BackupError) as err:
        backup.run_backup(env.home)
    assert SECRET not in " ".join(seen["cmd"])
    assert "credential.helper=" in seen["cmd"]
    assert (seen["user"], seen["pass"]) == ("x-access-token\n", SECRET + "\n")
    assert seen["prompt"] == "0"
    assert not (env.home / seen["askpass"]).exists()  # removed after the push
    assert not list(env.home.glob(".askpass-*"))
    assert SECRET not in str(err.value)
    assert SECRET not in (env.home / backup.LOG_FILE).read_text()


def test_config_validation():
    assert (
        BackupCfg(remote="git@github.com:me/v.git").remote == "git@github.com:me/v.git"
    )
    assert BackupCfg(remote="  ").remote is None
    assert BackupCfg(remote="gh-backup:me/v.git").remote == "gh-backup:me/v.git"
    with pytest.raises(ValueError, match="password or token"):
        BackupCfg(remote="https://me:tok@github.com/me/v.git")
    with pytest.raises(ValueError, match="user name"):
        BackupCfg(remote="https://ghp_abc123@github.com/me/v.git")
    with pytest.raises(ValueError, match="must be an https"):
        BackupCfg(remote="ext::ssh -c id")
    with pytest.raises(ValueError, match="must be an https"):
        BackupCfg(remote="--upload-pack=touch /tmp/x")
    with pytest.raises(ValueError, match="must be an https"):
        BackupCfg(remote="ext::sh -c id")
    with pytest.raises(ValueError, match="invalid backup.branch"):
        BackupCfg(branch="-x")
    with pytest.raises(ValueError, match="invalid backup.branch"):
        BackupCfg(branch="a..b")
    with pytest.raises(ValueError, match="invalid cron"):
        BackupCfg(schedule="nope")


def test_bad_config_is_a_config_error(fathom_env):
    set_backup(fathom_env, "  remote: https://u:p@host/x.git\n")
    with pytest.raises(ConfigError):
        load_config(fathom_env.home)


def test_scheduler_adds_and_removes_the_backup_job(fathom_env, remote):
    env = fathom_env
    sched = build_scheduler(env.home, lambda name: None)
    sched.start(paused=True)
    try:
        assert backup.JOB_ID not in [j.id for j in sched.get_jobs()]
        set_backup(env, f"  remote: {remote}\n  schedule: '15 2 * * *'\n")
        from fathom.core.scheduler import sync_jobs

        sync_jobs(sched, env.home, lambda name: None)
        job = sched.get_job(backup.JOB_ID)
        assert job is not None
        assert (job.next_run_time.hour, job.next_run_time.minute) == (2, 15)
        cfg = env.home / "config.yaml"
        cfg.write_text(cfg.read_text() + "  enabled: false\n", encoding="utf-8")
        sync_jobs(sched, env.home, lambda name: None)
        assert sched.get_job(backup.JOB_ID) is None
    finally:
        sched.shutdown(wait=False)


def test_scheduled_failure_notifies_and_never_raises(fathom_env, tmp_path, monkeypatch):
    env = fathom_env
    set_backup(env, f"  remote: {tmp_path / 'missing.git'}\n")
    calls = []
    monkeypatch.setattr(notify, "announce", lambda *a: calls.append(a))
    backup.scheduled_backup(env.home)
    assert len(calls) == 1
    _home, routine, outcome, thread = calls[0]
    assert (routine, outcome) == ("fathom:backup", "error") and thread.startswith(
        "backup-"
    )
    assert backup.history(env.home)[0]["ok"] is False
    assert "backup failed" in notify.message("fathom:backup", "error")
    assert "routines.log" in notify.message("backup", "error")  # a routine of that name


def test_cli_run_and_status(fathom_env, remote):
    env = fathom_env
    r = runner.invoke(app, ["backup", "status"])
    assert r.exit_code == 0 and "No backup remote" in r.output
    r = runner.invoke(app, ["backup", "run"])
    assert r.exit_code == 1 and "no backup remote" in r.output
    set_backup(env, f"  remote: {remote}\n")
    r = runner.invoke(app, ["backup", "run"])
    assert r.exit_code == 0, r.output
    assert "Backup done" in r.output
    r = runner.invoke(app, ["backup", "status"])
    assert r.exit_code == 0 and "ok" in r.output and str(remote) in r.output


@pytest.fixture
def client(fathom_env):
    changed: list[int] = []
    web = create_app(
        fathom_env.home, TOKEN, on_routines_changed=lambda: changed.append(1)
    )
    with TestClient(web) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        c.changed = changed  # type: ignore[attr-defined]
        yield c


def test_web_settings_and_backup_now(fathom_env, remote, client):
    env = fathom_env
    data = client.get("/api/backup").json()
    assert data["remote"] is None and data["next_run"] is None and data["history"] == []
    assert client.post("/api/backup/run").status_code == 502
    r = client.put(
        "/api/settings/backup", json={"remote": str(remote), "schedule": "0 4 * * *"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["rescheduled"] is True and client.changed == [1]
    assert r.json()["next_run"] is not None
    assert load_config(env.home).backup.schedule == "0 4 * * *"
    r = client.post("/api/backup/run")
    assert r.status_code == 200, r.text
    assert r.json()["backup"]["history"][0]["ok"] is True
    # turning it off keeps the settings
    r = client.put("/api/settings/backup", json={"enabled": False})
    assert r.json()["enabled"] is False and r.json()["next_run"] is None
    assert load_config(env.home).backup.remote == str(remote)
    # an invalid value is refused and nothing changes
    r = client.put("/api/settings/backup", json={"remote": "https://u:p@h/x.git"})
    assert r.status_code == 422
    assert load_config(env.home).backup.remote == str(remote)


def test_web_hides_the_user_part_and_keeps_it_on_save(fathom_env, client):
    env = fathom_env
    set_backup(
        env,
        "  remote: ssh://zed@example.invalid/v.git\n  auth_env: FT_BACKUP_TOKEN\n",
    )
    data = client.get("/api/backup").json()
    assert data["remote"] == "ssh://example.invalid/v.git"
    assert data["auth_set"] is False
    set_secret(env.home, "FT_BACKUP_TOKEN", SECRET)
    assert client.get("/api/backup").json()["auth_set"] is True
    r = client.put(
        "/api/settings/backup", json={"remote": data["remote"], "branch": "vault"}
    )
    assert r.status_code == 200, r.text
    b = load_config(env.home).backup
    assert (b.remote, b.branch) == ("ssh://zed@example.invalid/v.git", "vault")
    uses = client.get("/api/secrets").json()
    assert SECRET not in json.dumps(uses)
    assert "vault backup" in json.dumps(uses)


def test_remote_refusal_reason_is_reported(fathom_env, remote):
    env = fathom_env
    hook = remote / "hooks/pre-receive"
    hook.write_text("#!/bin/sh\necho 'protected branch' >&2\nexit 1\n")
    hook.chmod(0o755)
    set_backup(env, f"  remote: {remote}\n")
    with pytest.raises(backup.BackupError, match="remote refused the push"):
        backup.run_backup(env.home)


def test_users_own_ssh_command_is_kept(fathom_env, monkeypatch):
    env = fathom_env
    set_backup(env, "  remote: gh-backup:me/v.git\n")
    seen = []
    real_run = subprocess.run

    def fake_run(cmd, **kw):
        if "push" in cmd:
            seen.append(kw["env"].get("GIT_SSH_COMMAND"))
            return subprocess.CompletedProcess(cmd, 0, "=\tHEAD\t[up to date]\n", "")
        return real_run(cmd, **kw)

    monkeypatch.setattr(backup.subprocess, "run", fake_run)
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    monkeypatch.delenv("GIT_SSH", raising=False)
    backup.run_backup(env.home)
    git("config", "core.sshCommand", "ssh -i ~/.ssh/backup_key", cwd=env.vault)
    backup.run_backup(env.home)
    assert seen == ["ssh -o BatchMode=yes", None]
