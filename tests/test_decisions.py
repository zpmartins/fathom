"""The decision log: offline, no model."""

# ruff: noqa: F811
from __future__ import annotations

import json
import subprocess
from datetime import date, datetime

import pytest
from test_session import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import decisions
from fathom.core.quick_capture import add_capture, parse_capture
from fathom.core.status_pages import dashboard_data, load_portfolio
from fathom.core.vault import Vault

NOW = datetime(2026, 12, 19, 9, 30)

INITIATIVE = """---
type: initiative
title: Project Atlas
status: green
status_reason: fine, see [[2026-12-13-steering]]
status_date: 2026-12-13
---
# Project Atlas

## Status

Fine, see [[2026-12-13-steering]].

## Recent decisions

- Some prose the agent wrote.
"""

PLATFORM = """---
type: platform
title: Tidepool
---
# Tidepool

## Status
"""

MEETING = """---
type: meeting
title: Atlas steering
date: 2026-12-13
initiatives: ["[[atlas]]"]
---
# Atlas steering

## Decisions

- Dual-run the tide gauges for 7 days ([[data-contracts|contracts]]).
  - because the bucket is cheap
- Tidepool keeps raw data 90 days #platform/tidepool
- [ ] not a decision, a to-do
- None

## Action items

- [ ] Book the room
"""

EMPTY_MEETING = """---
type: meeting
title: Sync
date: 2026-12-10
---
# Sync

## Decisions

- (none)
"""


@pytest.fixture
def env(base_env):
    v = base_env.vault
    for rel, text in {
        "wiki/initiatives/atlas.md": INITIATIVE,
        "wiki/platforms/tidepool.md": PLATFORM,
        "wiki/meetings/2026-12-13-steering.md": MEETING,
        "wiki/meetings/2026-12-10-sync.md": EMPTY_MEETING,
    }.items():
        p = v / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    Vault(v).commit("pages")
    return base_env


def head(env) -> str:
    return subprocess.run(
        ["git", "-C", str(env.vault), "log", "-1", "--format=%s"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_meeting_decisions_carry_date_and_subjects(env):
    found = decisions.from_meetings(Vault(env.vault))
    assert [d.text for d in found] == [
        "Dual-run the tide gauges for 7 days ([[data-contracts|contracts]]).",
        "Tidepool keeps raw data 90 days",
    ]
    assert found[0].when == "2026-12-13" and found[0].page == "2026-12-13-steering"
    assert found[0].scopes == (("initiatives", "atlas"),)
    assert found[1].scopes == (("initiatives", "atlas"), ("platforms", "tidepool"))


def test_a_captured_decision_is_logged_and_listed(env):
    vault = Vault(env.vault)
    cap = add_capture(vault, "decision: Atlas moves to eu-west #initiative/atlas", now=NOW, source="cli")
    assert cap.kind == "decision" and cap.text == "Atlas moves to eu-west"
    assert cap.tags == ["#initiative/atlas"]
    log = (env.vault / decisions.LOG).read_text(encoding="utf-8")
    assert "- 2026-12-19 Atlas moves to eu-west #initiative/atlas" in log
    assert head(env) == "fathom: logged decision (cli): Atlas moves to eu-west"
    # the refresh listed it on the initiative page, newest first, with the
    # meeting's decisions, and kept the agent's prose
    page = (env.vault / "wiki/initiatives/atlas.md").read_text(encoding="utf-8")
    block = page.split("<!-- decisions:start -->\n")[1].split("\n<!-- decisions:end -->")[0]
    assert block.splitlines() == [
        "- 2026-12-19 Atlas moves to eu-west",
        "- 2026-12-13 Dual-run the tide gauges for 7 days ([[data-contracts|contracts]]). ([[2026-12-13-steering]])",
        "- 2026-12-13 Tidepool keeps raw data 90 days ([[2026-12-13-steering]])",
    ]
    assert "- Some prose the agent wrote." in page
    assert "## Decision log" in page
    plat = (env.vault / "wiki/platforms/tidepool.md").read_text(encoding="utf-8")
    assert "Tidepool keeps raw data 90 days" in plat
    assert "Atlas moves to eu-west" not in plat
    # the log page lists every decision by the page it concerns
    all_block = log.split("<!-- decisions-all:start -->\n")[1]
    assert all_block.startswith("### [[atlas|Project Atlas]]")
    assert "### [[tidepool|Tidepool]]" in all_block


def test_a_decision_with_no_subject_and_an_empty_one(env):
    vault = Vault(env.vault)
    add_capture(vault, "Decision - we stop the Friday demo", now=NOW)
    log = (env.vault / decisions.LOG).read_text(encoding="utf-8")
    assert "### Not linked to a page\n\n- 2026-12-19 we stop the Friday demo" in log
    with pytest.raises(ValueError, match="say what was decided"):
        add_capture(vault, "decision: #initiative/atlas", now=NOW)
    with pytest.raises(ValueError, match="at most 500"):
        add_capture(vault, "decision: " + "x" * 501, now=NOW)
    # "decision-making" is a word, not the prefix: a to-do
    cap = add_capture(vault, "Decision-making workshop prep by 2026-12-20", now=NOW)
    assert cap.kind == "todo" and cap.text == "Decision-making workshop prep"
    with pytest.raises(ValueError, match="not a to-do"):
        parse_capture("decision: x", vault, date(2026, 12, 19))


def test_tags_stop_before_punctuation():
    assert decisions.split_tags("Ship v2 in March #initiative/billing.") == (
        "Ship v2 in March.",
        (("initiatives", "billing"),),
    )
    assert decisions.split_tags("x #platform/a-b, then y")[1] == (("platforms", "a-b"),)


def test_the_page_block_caps_and_says_where_the_rest_is():
    many = [
        decisions.Decision(f"2026-12-{i:02d}", f"d{i}", "decisions", "log")
        for i in range(20, 0, -1)
    ]
    block = decisions.page_block(many).splitlines()
    assert len(block) == decisions.SHOWN + 1
    assert block[-1] == "- … 5 older in [[decisions]]"
    assert decisions.page_block([]).startswith("None yet")
    assert "[[" not in decisions.page_block([])  # no link to a page not made yet


def test_progress_and_cli(env):
    vault = Vault(env.vault)
    add_capture(vault, "decision: Atlas moves to eu-west #initiative/atlas", now=NOW)
    data = dashboard_data(vault, date(2026, 12, 19))
    atlas = next(i for i in data["initiatives"] if i["stem"] == "atlas")
    assert atlas["decisions"][0]["text"] == "Atlas moves to eu-west"
    assert atlas["decisions"][1]["origin"] == "meeting"
    assert atlas["decisions"][1]["text"] == "Dual-run the tide gauges for 7 days (contracts)."
    assert len(load_portfolio(vault).all_decisions) == 3

    runner = CliRunner()
    r = runner.invoke(app, ["decisions", "--page", "tidepool"])
    assert r.exit_code == 0, r.output
    assert r.output.strip() == (
        "2026-12-13  Tidepool keeps raw data 90 days  [2026-12-13-steering]"
    )
    r = runner.invoke(app, ["decisions", "--json"])
    rows = json.loads(r.output)
    assert rows[0]["text"] == "Atlas moves to eu-west" and rows[0]["origin"] == "log"
    r = runner.invoke(app, ["decisions", "--page", "nope"])
    assert r.exit_code == 1 and "no initiative" in r.output
    r = runner.invoke(app, ["capture", "decision: keep the demo #platform/tidepool"])
    assert r.exit_code == 0, r.output
    assert "Decision: keep the demo #platform/tidepool" in r.output
