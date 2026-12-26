"""`fathom demo`: the sample world is created offline and shows up everywhere."""

from __future__ import annotations

import json
import subprocess
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from fathom.cli.app import app as cli_app
from fathom.core import models
from fathom.core.actions import scan_actions
from fathom.core.config import load_config
from fathom.core.vault import Vault
from fathom.web.app import create_app

TOKEN = "demo-token-1234567"


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    (h / "config.yaml").write_text(
        "# my config\n"
        f"vault: {tmp_path / 'old-vault'}\n"
        "models:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: main\n"
        "search:\n  embedding_profile: null\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FATHOM_HOME", str(h))
    monkeypatch.delenv("FATHOM_VAULT", raising=False)
    return h


def test_demo_creates_a_lived_in_world(home, tmp_path):
    vault = tmp_path / "demo"
    r = CliRunner().invoke(cli_app, ["demo", "--vault", str(vault)])
    assert r.exit_code == 0, r.output
    assert "waiting for you" in r.output and "fathom init --vault" in r.output
    assert models.MODEL_OVERRIDE is None  # the scripted stand-in is gone

    cfg = load_config(home)
    assert cfg.vault == vault.resolve()
    assert "# my config" in (home / "config.yaml").read_text()
    assert cfg.routines["friday-wins"].schedule == "0 16 * * 5"
    # the evaluation questions about the demo (F-024) are ready to run
    assert "tidepool-lead" in (home / "evals.yaml").read_text(encoding="utf-8")

    # pages, derived blocks and action items with dates around today
    atlas = (vault / "wiki/initiatives/atlas.md").read_text()
    assert "<!-- scope:start -->" in atlas
    items = scan_actions(Vault(vault))
    today = date.today()
    assert any(i.due and i.due < today and not i.done for i in items)
    assert any(i.due == today for i in items)
    assert not (vault / "wiki/analyses/harbor-kickoff-draft.md").exists()

    # a backdated history
    dates = subprocess.run(
        ["git", "log", "--format=%as"],
        cwd=vault,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert min(dates) <= (today - timedelta(days=10)).isoformat()

    audit = [json.loads(x) for x in (home / "audit.jsonl").read_text().splitlines()]
    assert any(a["decision"] == "approved" and a["tool"] == "delete" for a in audit)

    with TestClient(create_app(home, TOKEN)) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        pending = c.get("/api/approvals").json()["pending"]
        assert sorted(p["kind"] for p in pending) == ["approval", "question"]
        threads = {t["id"] for t in c.get("/api/threads").json()["threads"]}
        assert {"demo-atlas-status", f"routine-daily-brief-{today}"} <= threads
        msgs = c.get("/api/threads/demo-atlas-status").json()["messages"]
        assert "amber" in msgs[-1]["text"]
        agents = {a["name"]: a for a in c.get("/api/settings/agents").json()["agents"]}
        assert agents["release-scribe"]["source"] == "custom"
        servers = {s["name"]: s for s in c.get("/api/settings/mcp").json()["servers"]}
        assert servers["github"]["disabled"] and servers["tracker"]["disabled"]
        runs = c.get("/api/activity").json()["routine_runs"]
        assert len(runs) >= 8

        # the progress dashboards have weeks of history to draw
        dash = c.get("/api/dashboard?days=90").json()
        assert {i["stem"] for i in dash["initiatives"]} == {
            "atlas",
            "kelp",
            "lighthouse",
            "compass",
        }
        kelp = dash["history"]["initiatives"]["kelp"]
        known = [x for x in kelp["counts"] if x]
        assert len(known) >= 50 and known[0] != known[-1]
        assert {"green", "amber", "red"} <= set(kelp["status"])
        assert dash["history"]["overall"][-1][1] > dash["history"]["overall"][-40][1]
        assert c.get("/api/dashboard?days=3").status_code == 400


def test_demo_refuses_a_folder_with_files_and_keeps_existing_things(home, tmp_path):
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "notes.md").write_text("mine")
    r = CliRunner().invoke(cli_app, ["demo", "--vault", str(busy)])
    assert r.exit_code == 1 and "not empty" in r.output
    assert load_config(home).vault == tmp_path / "old-vault"

    mine = home / "agents" / "release-scribe"
    mine.mkdir(parents=True)
    (mine / "agent.yaml").write_text(
        "name: release-scribe\ndescription: mine\n", encoding="utf-8"
    )
    (mine / "prompt.md").write_text("my prompt", encoding="utf-8")
    (home / "evals.yaml").write_text("my questions", encoding="utf-8")
    cfg = home / "config.yaml"
    cfg.write_text(
        cfg.read_text().replace(
            "  model: main\n", "  model: main\n  agents_dirs: [agents]\n"
        )
    )
    r = CliRunner().invoke(cli_app, ["demo", "--vault", str(tmp_path / "fresh")])
    assert r.exit_code == 0, r.output
    assert "already exists" in r.output
    assert (mine / "prompt.md").read_text() == "my prompt"
    assert (home / "evals.yaml").read_text() == "my questions"


def test_demo_checks_fathom_vault_before_touching_the_config(
    home, tmp_path, monkeypatch
):
    monkeypatch.setenv("FATHOM_VAULT", str(tmp_path / "elsewhere"))
    before = (home / "config.yaml").read_text()
    r = CliRunner().invoke(cli_app, ["demo", "--vault", str(tmp_path / "demo")])
    assert r.exit_code != 0 and "FATHOM_VAULT" in r.output
    assert (home / "config.yaml").read_text() == before
    assert not (tmp_path / "demo").exists() or not any((tmp_path / "demo").iterdir())


def test_demo_never_adds_made_up_runs_to_a_real_routines_log(home, tmp_path):
    real = json.dumps({"routine": "daily-brief", "status": "ok"}) + "\n"
    (home / "routines.log").write_text(real, encoding="utf-8")
    r = CliRunner().invoke(cli_app, ["demo", "--vault", str(tmp_path / "demo")])
    assert r.exit_code == 0, r.output
    text = (home / "routines.log").read_text()
    assert text.startswith(real)
    # only the demo's own run of today's brief follows (a real, offline run)
    added = [json.loads(ln) for ln in text[len(real) :].splitlines()]
    assert [x["thread"] for x in added] == [
        f"routine-daily-brief-{date.today().isoformat()}"
    ]
