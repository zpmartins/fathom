"""Waiting on others (core/waiting_on.py): open to-dos other people owe you,
the API, the CLI and the config. Offline: no model is called."""

# ruff: noqa: F811
from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.core.config import load_config
from fathom.core.vault import Vault
from fathom.core.waiting_on import nudge_text, waiting_on
from fathom.web.app import create_app

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
TODAY = date.today()
PAST = (TODAY - timedelta(days=3)).isoformat()
LATER = (TODAY + timedelta(days=4)).isoformat()


@pytest.fixture
def env(base_env):
    return base_env


def seed(env, rel: str, text: str) -> None:
    page = env.vault / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(text, encoding="utf-8")


@pytest.fixture
def seeded(env):
    seed(
        env, "wiki/people/ana-silva.md", "---\ntitle: Ana Silva\naliases: [Ana]\n---\n"
    )
    seed(env, "wiki/people/bob-lee.md", "---\ntitle: Bob Lee\n---\n")
    seed(
        env,
        "wiki/meetings/2026-11-02-sync.md",
        "---\ntype: meeting\ntitle: Sync\ndate: 2026-11-02\n---\n# Sync\n\n"
        f"- [ ] Mine 👤 [[Ana]] 📅 {PAST} ^a-0001\n"
        f"- [ ] Bob late 👤 [[Bob Lee]] 📅 {PAST} ^a-0002\n"
        f"- [ ] Bob later 👤 [[bob-lee]] 📅 {LATER} ^a-0003\n"
        "- [ ] Carla thing 👤 [[Carla]] ^a-0004\n"
        "- [ ] Nobody's ^a-0005\n"
        f"- [x] Bob done 👤 [[Bob Lee]] 📅 {PAST} ^a-0006\n",
    )
    seed(
        env,
        "wiki/inbox.md",
        "---\ntype: inbox\n---\n## To-dos\n\n- [ ] Carla two 👤 [[Carla]] ^a-0007\n",
    )
    Vault(env.vault).commit("seed")
    return env


def test_groups_by_person_most_overdue_first(seeded):
    groups = waiting_on(Vault(seeded.vault), ["Ana Silva"], TODAY)
    assert [(g.owner, g.page, [i.id for i in g.items], g.overdue) for g in groups] == [
        ("Bob Lee", "wiki/people/bob-lee.md", ["0002", "0003"], 1),
        ("Carla", None, ["0004", "0007"], 0),
    ]
    bob = groups[0]
    assert bob.items[0].since == "2026-11-02" and groups[1].items[1].since is None
    assert bob.to_json()["overdue"] == 1 and "Hi Bob," in bob.to_json()["nudge"]


def test_me_matches_alias_email_or_page_name(seeded):
    for me in (["ana"], ["ana-silva"], ["[[Ana Silva]]"]):
        owners = [g.owner for g in waiting_on(Vault(seeded.vault), me, TODAY)]
        assert "Ana" not in owners, me


def test_nudge_text():
    from fathom.core.waiting_on import Owed, OwedItem

    one = Owed(
        "Bob Lee", None, [OwedItem("1", "Send the plan", "2026-12-01", True, "p", None)]
    )
    assert (
        nudge_text(one) == "Hi Bob, any news on Send the plan (due 2026-12-01)? Thanks!"
    )
    many = Owed(
        "[[Carla]]",
        None,
        [OwedItem(str(i), f"T{i}", None, False, "p", None) for i in range(7)],
    )
    text = nudge_text(many)
    assert text.startswith("Hi Carla, a quick check on these:")
    assert "- T4" in text and "- T5" not in text and "(and 2 more)" in text


def test_api_and_setting_me(seeded):
    with TestClient(create_app(seeded.home, TOKEN)) as c:
        c.headers.update(AUTH)
        assert c.get("/api/waiting-on").json() == {"me": [], "people": []}
        assert c.get("/api/today").json()["waiting_on"]["me_set"] is False
        r = c.post("/api/me", json={"names": [" Ana Silva ", "Ana", "Ana", ""]})
        assert r.status_code == 200 and r.json() == {"me": ["Ana Silva", "Ana"]}
        assert load_config(seeded.home).me == ["Ana Silva", "Ana"]
        data = c.get("/api/waiting-on").json()
        assert [p["owner"] for p in data["people"]] == ["Bob Lee", "Carla"]
        assert data["people"][0]["nudge"].startswith("Hi Bob,")
        summary = c.get("/api/today").json()["waiting_on"]
        assert summary == {
            "me_set": True,
            "people": 2,
            "items": 4,
            "overdue": 1,
            "top": [
                {
                    "owner": "Bob Lee",
                    "page": "wiki/people/bob-lee.md",
                    "count": 2,
                    "overdue": 1,
                },
                {"owner": "Carla", "page": None, "count": 2, "overdue": 0},
            ],
        }
        assert c.post("/api/me", json={"names": ["x" * 121]}).status_code == 422
        assert c.post("/api/me", json={"names": ["a"] * 21}).status_code == 422


def test_cli(seeded):
    from fathom.cli.app import app

    r = CliRunner().invoke(app, ["actions", "waiting"])
    assert r.exit_code != 0 and "me: [Your Name]" in r.output
    cfg = seeded.home / "config.yaml"
    cfg.write_text(cfg.read_text() + "\nme: [Ana Silva]\n", encoding="utf-8")
    r = CliRunner().invoke(app, ["actions", "waiting", "--nudge"])
    assert r.exit_code == 0, r.output
    assert "Bob Lee (2, 1 overdue)" in r.output and "Bob late" in r.output
    assert "since 2026-11-02" in r.output and "Hi Bob," in r.output
    assert "Mine" not in r.output


def test_demo_says_who_you_are(tmp_path, monkeypatch):
    from fathom.core.demo import DEMO_ME, seed_demo

    home = tmp_path / "home"
    monkeypatch.setenv("FATHOM_HOME", str(home))
    monkeypatch.delenv("FATHOM_VAULT", raising=False)
    seed_demo(home, tmp_path / "vault")
    assert load_config(home).me == [DEMO_ME]
    groups = waiting_on(Vault(tmp_path / "vault"), [DEMO_ME])
    assert groups and all(g.owner != DEMO_ME for g in groups)
