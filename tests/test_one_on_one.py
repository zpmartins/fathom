"""1:1 pages: offline, no model."""

# ruff: noqa: F811
from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient
from test_session import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import one_on_one as o
from fathom.core.vault import Vault
from fathom.web.app import create_app

TODAY = date(2026, 12, 19)
TOKEN = "test-token-123456"


def person(title: str, extra: str = "", body: str = "") -> str:
    return f"---\ntype: person\ntitle: {title}\n{extra}---\n# {title}\n{body}"


def meeting(day: str, title: str, who: list[str], questions: str = "", actions: str = "") -> str:
    people = ", ".join(f'"[[{w}]]"' for w in who)
    return (
        f"---\ntype: meeting\ntitle: {title}\ndate: {day}\nattendees: [{people}]\n---\n"
        f"# {title}\n\n## Summary\n\n{title} went fine.\n\n## Decisions\n\n- None\n\n"
        f"## Action items\n\n{actions}\n## Open questions\n\n{questions}\n"
    )


@pytest.fixture
def env(base_env):
    v = base_env.vault
    pages = {
        "wiki/people/ana-silva.md": person("Ana Silva", "aliases: [Ana]\n"),
        "wiki/people/ravi-menon.md": person(
            "Ravi Menon", body="\n## Next 1:1\n\n- His promotion case\n"
        ),
        "wiki/people/lena-fischer.md": person("Lena Fischer"),
        "wiki/people/old-friend.md": person("Old Friend", "one_on_one: true\n"),
        "wiki/people/sam-okafor.md": person("Sam Okafor", "one_on_one: false\n"),
        "wiki/meetings/2026-12-01-sync.md": meeting(
            "2026-12-01", "Budget sync", ["Ana Silva", "Ravi Menon", "Sam Okafor"],
            actions="- [ ] Send the budget 👤 [[Ana Silva]] 📅 2026-12-10 ^a-aa01\n",
        ),
        "wiki/meetings/2026-12-15-review.md": meeting(
            "2026-12-15", "Cost review", ["Ana Silva", "Ravi Menon", "Lena Fischer", "Sam Okafor"],
            questions="- Who signs off [[kelp]] savings?\n",
            actions=(
                "- [ ] Update the forecast 👤 [[Ravi Menon]] 📅 2026-12-17 ^a-rr01\n"
                "- [ ] Share the invoice lines 👤 [[Ravi Menon]] 📅 2026-12-22 ^a-rr02\n"
            ),
        ),
        "wiki/meetings/2026-09-01-old.md": meeting("2026-09-01", "Old one", ["Ana Silva", "Lena Fischer"]),
        "wiki/inbox.md": "# Inbox\n\n## To-dos\n\n- [ ] Ask [[Ravi Menon]] about travel 👤 [[Ana Silva]] ^a-aa02\n- [x] Done thing 👤 [[Ravi Menon]] ^a-rr03\n",
    }
    for rel, text in pages.items():
        p = v / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    Vault(v).commit("pages")
    return base_env


def test_people_met_often(env):
    found = o.frequent(Vault(env.vault), ["Ana Silva"], TODAY)
    stems = [p["stem"] for p in found]
    # Ravi: 2 meetings in 60 days; Lena: 1 (the other is too old); Sam: opted
    # out; Old Friend: opted in; Ana is the owner
    assert stems == ["ravi-menon", "old-friend"]
    assert found[0] == {"stem": "ravi-menon", "title": "Ravi Menon", "meetings": 2, "last": "2026-12-15"}


def test_the_view_both_ways_with_an_agenda(env):
    view = o.build(Vault(env.vault), "Ravi Menon", ["Ana"], TODAY)
    assert [i.text for i in view.theirs] == ["Update the forecast", "Share the invoice lines"]
    assert view.theirs[0].overdue and not view.theirs[1].overdue
    # mine: names him, or came out of a meeting he was in
    assert sorted(i.id for i in view.mine) == ["aa01", "aa02"]
    assert [m["stem"] for m in view.meetings] == ["2026-12-15-review", "2026-12-01-sync"]
    assert view.questions == [{"text": "Who signs off kelp savings?", "meeting": "2026-12-15-review", "date": "2026-12-15"}]
    assert view.agenda == [
        "His promotion case",
        "Ravi owes: Update the forecast (overdue since 2026-12-17)",
        "You owe: Send the budget (overdue since 2026-12-10)",
        "Open from 2026-12-15: Who signs off kelp savings?",
        "Due soon: Share the invoice lines (2026-12-22)",
    ]
    md = o.markdown(view)
    assert md.startswith("## 1:1 with Ravi Menon\n\n### Agenda\n\n- His promotion case")
    assert "- [ ] Share the invoice lines (due 2026-12-22)" in md
    with pytest.raises(ValueError, match="no person page"):
        o.build(Vault(env.vault), "Nobody", ["Ana"], TODAY)


def test_without_me_there_is_no_your_side(env):
    view = o.build(Vault(env.vault), "ravi-menon", [], TODAY)
    assert view.knows_me is False and view.mine == []
    assert "### You owe" not in o.markdown(view)


def test_cli_and_web(env):
    cfg = env.home / "config.yaml"
    cfg.write_text(cfg.read_text() + "me: [Ana Silva]\n", encoding="utf-8")
    runner = CliRunner()
    r = runner.invoke(app, ["one-on-one"])
    assert r.exit_code == 0, r.output
    assert "Old Friend  (" in r.output
    r = runner.invoke(app, ["one-on-one", "Ravi Menon"])
    assert r.exit_code == 0 and "### You owe" in r.output
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        body = c.get("/api/one-on-ones").json()
        assert body["knows_me"] is True
        # (who is "often" depends on today's date; the core test pins it)
        assert "old-friend" in [p["stem"] for p in body["people"]]
        view = c.get("/api/people/ravi-menon/one-on-one").json()
        assert view["title"] == "Ravi Menon" and view["markdown"].startswith("## 1:1")
        assert c.get("/api/people/nobody/one-on-one").status_code == 404


def test_future_and_undated_meetings_are_left_out(env):
    v = env.vault
    (v / "wiki/meetings/2026-12-30-planned.md").write_text(
        meeting("2026-12-30", "Planned", ["Ana Silva", "Ravi Menon"], questions="- Not yet asked?\n"),
        encoding="utf-8",
    )
    (v / "wiki/meetings/notes-ravi.md").write_text(
        meeting("soon", "No date", ["Ana Silva", "Ravi Menon"]), encoding="utf-8"
    )
    view = o.build(Vault(v), "ravi-menon", ["Ana"], TODAY)
    assert [m["stem"] for m in view.meetings] == ["2026-12-15-review", "2026-12-01-sync"]
    assert view.questions[0]["text"] == "Who signs off kelp savings?"
    assert o.frequent(Vault(v), ["Ana Silva"], TODAY)[0]["meetings"] == 2
