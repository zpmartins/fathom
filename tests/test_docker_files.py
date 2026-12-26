"""The Docker packaging files: bind mounts, user, env, and no secrets in the image."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _service() -> dict:
    data = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    return data["services"]["fathom"]


def test_compose_mounts_user_and_restart():
    svc = _service()
    vols = svc["volumes"]
    assert any(v.endswith(":/vault") for v in vols)
    assert any(v.endswith(":/fathom-home") for v in vols)
    assert "FATHOM_UID" in svc["user"] and "FATHOM_GID" in svc["user"]
    assert svc["restart"] == "unless-stopped"
    assert "host.docker.internal:host-gateway" in svc["extra_hosts"]
    assert svc["command"] == ["serve", "--host", "0.0.0.0"]
    assert svc["stdin_open"] is True and svc["tty"] is True
    # the web UI is published on the host's localhost only
    assert all(p.startswith("127.0.0.1:") for p in svc["ports"])
    assert svc["init"] is True and svc["stop_grace_period"] == "5m"


def test_dockerfile_env_and_no_secrets():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "FATHOM_HOME=/fathom-home" in text
    assert "FATHOM_VAULT=/vault" in text
    # serve may listen on 0.0.0.0 inside the image only (ADR-0017)
    assert "FATHOM_CONTAINER=1" in text
    assert 'ENTRYPOINT ["fathom"]' in text
    assert "git" in text and "safe.directory /vault" in text
    assert "uv sync --frozen --no-dev" in text
    assert "USER 1000" in text
    copies = [ln for ln in text.splitlines() if ln.strip().startswith("COPY")]
    assert copies and not any(".env" in ln for ln in copies)


def test_dockerignore_excludes_secrets_and_state():
    lines = {
        ln.strip()
        for ln in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    }
    assert {".env", "**/.env", ".git", ".venv", ".superpowers", "tests"} <= lines
    # the host's node_modules (maybe macOS binaries) must not replace the
    # image's own, and a stale local build must not ride along
    assert {"web/node_modules", "src/fathom/web/static"} <= lines


def test_dockerfile_installs_tzdata_for_tz():
    """TZ (documented for `fathom serve`) needs the system zone data."""
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    (install,) = [ln for ln in text.splitlines() if "apt-get install" in ln]
    assert {"git", "tzdata"} <= set(install.split())
