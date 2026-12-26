"""Communities (F-023): communities of practice, guilds and other recurring
meetings on a subject, next to initiatives and platforms."""

# ruff: noqa: F811
from __future__ import annotations

from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app as cli
from fathom.core.actions import scan_actions
from fathom.core.agenda import Event
from fathom.core.attachments import attach, list_files
from fathom.core.derived import refresh_derived
from fathom.core.graph import build_graph, neighbors
from fathom.core.mcp_server import READ_TOOLS, portfolio_status
from fathom.core.prep import build_prep, render
from fathom.core.quick_capture import add_capture, parse_capture
from fathom.core.search.chunks import chunk_document
from fathom.core.search.keyword import keyword_search
from fathom.core.status_pages import (
    COMMUNITY,
    _community_row,
    _members,
    dashboard_data,
    load_portfolio,
    status_check,
)
from fathom.core.vault import Vault
from fathom.core.worklog import Pages, link_names
from fathom.web.app import create_app

TOKEN = "test-token-123456"
TODAY = date(2026, 12, 10)
NOW = datetime(2026, 12, 10, 9, 30)

GUILD = """---
type: community
title: Architecture guild
aliases: [Arch guild]
purpose: Share and agree architecture practice across the teams
format: Community of practice
cadence: Every other Thursday, 15:00
host: "[[Ana Silva]]"
members:
  - {person: "[[Bob Lee]]", role: Note taker}
  - "[[Mia Chen]]"
topics: [Event-driven design, ADRs]
channels: ["Chat: #arch-guild"]
---
# Architecture guild

## Purpose

Why we meet.

## Members

## Recent decisions

## Next steps

- [ ] Draft the ADR template 👤 [[Bob Lee]] 📅 2026-12-17 #community/architecture-guild ^a-ar01
- [x] Pick a cadence #community/architecture-guild ^a-ar02

## Open actions

## Meetings

## Network diagram
"""

MEETING = """---
type: meeting
title: Architecture guild
date: 2026-12-03
attendees: ["[[Ana Silva]]", "[[Bob Lee]]"]
communities: ["[[architecture-guild]]"]
---
# Architecture guild 3 December

## Summary

We agreed to write ADRs for every new service.
"""


def _person(v, stem, title):
    (v / "wiki" / "people" / f"{stem}.md").write_text(
        f"---\ntype: person\ntitle: {title}\n---\n# {title}\n", encoding="utf-8"
    )


@pytest.fixture
def env(base_env):
    v = base_env.vault
    for d in ("communities", "people", "meetings", "platforms"):
        (v / "wiki" / d).mkdir(parents=True, exist_ok=True)
    _person(v, "ana-silva", "Ana Silva")
    _person(v, "bob-lee", "Bob Lee")
    _person(v, "mia-chen", "Mia Chen")
    (v / "wiki" / "communities" / "architecture-guild.md").write_text(
        GUILD, encoding="utf-8"
    )
    (v / "wiki" / "meetings" / "2026-12-03-architecture-guild.md").write_text(
        MEETING, encoding="utf-8"
    )
    (v / "wiki" / "platforms" / "billing.md").write_text(
        "---\ntype: platform\ntitle: Billing\n---\n# Billing\n", encoding="utf-8"
    )
    vault = Vault(v)
    refresh_derived(vault, vault.changed_paths(), TODAY)
    vault.commit("setup")
    return base_env


def page(env, rel: str) -> str:
    return (env.vault / rel).read_text(encoding="utf-8")


def block(text: str, name: str) -> str:
    return text.split(f"<!-- {name}:start -->\n")[1].split(f"\n<!-- {name}:end -->")[0]


# -- the page and its blocks -------------------------------------------------------


def test_community_page_gets_members_actions_and_meetings(env):
    text = page(env, "wiki/communities/architecture-guild.md")
    members = block(text, "members")
    assert "- Kind: Community of practice" in members
    assert "- Cadence: Every other Thursday, 15:00" in members
    assert "- Last met: 2026-12-03" in members
    # the host comes first, with the role "host"
    assert members.index("[[ana-silva]] — host") < members.index(
        "[[bob-lee]] — Note taker"
    )
    assert "- [[mia-chen]]" in members and "- ADRs" in members
    actions = block(text, "community-actions")
    assert "Draft the ADR template" in actions and "Pick a cadence" not in actions
    assert block(text, "meetings") == "- [[2026-12-03-architecture-guild]] (2026-12-03)"
    assert "<!-- graph:start -->" in text


def test_a_host_also_listed_as_member_stays_the_host(env):
    fm = {
        "host": "[[Ana Silva]]",
        "members": [{"person": "[[Ana Silva]]", "role": "Sponsor"}, "[[Bob Lee]]"],
    }
    assert _members(fm) == [("Ana Silva", "host, Sponsor"), ("Bob Lee", None)]
    vault = Vault(env.vault)
    pf = load_portfolio(vault)
    info = next(c for c in pf.communities if c.stem == "architecture-guild")
    info.fm["members"] = [{"person": "[[Ana Silva]]", "role": "Sponsor"}]
    row = _community_row(info, pf)
    assert row[2] == "[[ana-silva]]"


def test_community_has_no_status_but_its_own_checks(env):
    vault = Vault(env.vault)
    assert status_check(vault, "architecture-guild") == []
    p = env.vault / "wiki" / "communities" / "empty.md"
    p.write_text(
        "---\ntype: community\ntitle: Empty\nphase: someday\nmembers: [{role: x}]\n---\n",
        encoding="utf-8",
    )
    problems = status_check(vault, "empty")
    assert "purpose is missing" in problems
    assert "cadence is missing (how often it meets)" in problems
    assert "no members or host" in problems
    assert "members entry has no person" in problems
    assert "invalid phase 'someday'" in problems
    assert "missing section: ## Purpose" in problems
    assert not any("status" in x for x in problems)


def test_a_community_may_not_share_a_stem_with_a_platform(env):
    (env.vault / "wiki" / "communities" / "billing.md").write_text(GUILD, "utf-8")
    assert any(
        "share the stem billing" in p for p in status_check(Vault(env.vault), "billing")
    )


def test_overview_people_and_dashboard_data(env):
    vault = Vault(env.vault)
    overview = page(env, "wiki/overview.md")
    table = block(overview, "portfolio-communities")
    assert "| Community | Cadence | Host | Members | Open actions | Last met |" in table
    assert (
        "| [[architecture-guild]] | Every other Thursday, 15:00 | [[ana-silva]] | 3 | 1 "
        "| 2026-12-03 |" in table
    )
    bob = page(env, "wiki/people/bob-lee.md")
    inv = block(bob, "involvement")
    assert "**Communities:**" in inv and "[[architecture-guild]] — Note taker" in inv
    assert "[[architecture-guild]]: 1" in inv  # Bob's open task, by its community
    data = dashboard_data(vault, TODAY)
    (c,) = data["communities"]
    assert c["stem"] == "architecture-guild" and c["purpose"].startswith("Share")
    assert c["members"][0] == {"person": "Ana Silva", "role": "host", "host": True}
    assert c["last_met"] == "2026-12-03" and c["open_tasks"] == 1
    assert c["meetings"] == [
        {
            "stem": "2026-12-03-architecture-guild",
            "date": "2026-12-03",
            "title": "Architecture guild",
        }
    ]
    assert [t["id"] for t in c["tasks"]["open"]] == ["ar01"]
    people = {p["stem"]: p for p in data["people"]}
    assert people["mia-chen"]["communities"][0]["stem"] == "architecture-guild"


def test_closed_communities_are_left_out_of_lists(env):
    p = env.vault / "wiki" / "communities" / "architecture-guild.md"
    p.write_text(GUILD.replace("cadence:", "phase: closed\ncadence:"), "utf-8")
    vault = Vault(env.vault)
    assert dashboard_data(vault, TODAY)["communities"] == []
    assert len(dashboard_data(vault, TODAY, include_closed=True)["communities"]) == 1
    assert load_portfolio(vault, TODAY).pages(COMMUNITY)[0].phase == "closed"


# -- the graph, search and the MCP server -------------------------------------------


def test_graph_links_members_and_meetings(env):
    g = build_graph(Vault(env.vault))
    assert g.nodes["architecture-guild"]["type"] == "community"
    kinds = {n: k for n, _, k in neighbors(g, "architecture-guild")}
    assert kinds["bob-lee"] == "member (Note taker)"
    assert kinds["ana-silva"] == "member (host)"
    assert "2026-12-03-architecture-guild" in kinds


def test_search_knows_a_pages_communities(env):
    ch = chunk_document("wiki/meetings/m.md", MEETING, 10_000)[0]
    assert ch.communities == ("architecture-guild",)
    own = chunk_document("wiki/communities/architecture-guild.md", GUILD, 10_000)[0]
    assert own.communities == ("architecture-guild",)
    vault = Vault(env.vault)
    hits = keyword_search(vault, "ADRs", 10, community="Architecture guild")
    assert {h.stem for h in hits} == {
        "architecture-guild",
        "2026-12-03-architecture-guild",
    }
    assert keyword_search(vault, "ADRs", 10, community="nothing") == []


def test_mcp_community_status(env):
    vault = Vault(env.vault)
    assert "community_status" in READ_TOOLS
    table = portfolio_status(vault, COMMUNITY, None)
    assert table.splitlines()[0].startswith("Community | Cadence")
    assert "[[architecture-guild]] | Every other Thursday, 15:00" in table
    one = portfolio_status(vault, COMMUNITY, "Architecture guild")
    assert "## Purpose" in one and "Problems found" not in one


# -- typed lines: worklog and quick capture ------------------------------------------


def test_worklog_links_a_guild_named_after_its_word(env):
    pages = Pages(Vault(env.vault))
    got = link_names("talked ADRs with Bob in the guild Architecture guild", pages)
    assert [r.stem for r in got.pages] == ["bob-lee", "architecture-guild"]
    assert [r.type for r in got.cued] == ["person", "community"]
    # an alias works too; the kind word before it makes it a tag-worthy cue
    got = link_names("prepped the arch guild", pages)
    assert [r.stem for r in got.pages] == ["architecture-guild"] and got.cued == []
    got = link_names("prepped the community arch guild", pages)
    assert [r.stem for r in got.cued] == ["architecture-guild"]


def test_quick_capture_tags_a_todo_for_its_guild(env):
    vault = Vault(env.vault)
    c = parse_capture(
        "write the ADR primer with @Bob in the guild Architecture guild by friday",
        vault,
        TODAY,
    )
    assert c.tags == ["#community/architecture-guild"]
    assert c.owner == "Bob Lee"
    # a name with no word for its kind gives no tag
    assert parse_capture("ask Architecture guild", vault, TODAY).tags == []
    cap = add_capture(
        vault, "todo: share the ADR primer in the community Arch guild", now=NOW
    )
    assert cap.line.endswith(f" #community/architecture-guild ^a-{cap.id}")
    item = next(i for i in scan_actions(vault) if i.id == cap.id)
    assert item.communities == ["architecture-guild"]
    text = page(env, "wiki/communities/architecture-guild.md")
    assert "share the ADR primer" in block(text, "community-actions")


# -- received files and prep ---------------------------------------------------------


def test_a_file_can_be_kept_with_a_community(env):
    vault = Vault(env.vault)
    att = attach(
        vault,
        b"ADR template v2",
        "adr-template.md",
        communities=["Architecture guild"],
        now=NOW,
    )
    assert att.communities == ["architecture-guild"] and att.commit
    (f,) = list_files(vault)
    assert f.communities == ["architecture-guild"]
    text = page(env, "wiki/communities/architecture-guild.md")
    assert f"[[{att.stem}]]: adr-template.md" in block(text, "files")
    again = attach(vault, b"ADR template v2", "x.md", platforms=["billing"], now=NOW)
    assert again.existing and again.communities == ["architecture-guild"]
    assert again.platforms == ["billing"]


def test_prep_names_the_community_of_a_calendar_event(env):
    vault = Vault(env.vault)
    ev = Event("e1", "Arch guild – December", "15:00", "16:00", ["Ana Silva"])
    p = build_prep(vault, ev, TODAY)
    assert p.community is not None and p.community.stem == "architecture-guild"
    assert p.community.last_met == "2026-12-03"
    assert p.community.last_meeting == "wiki/meetings/2026-12-03-architecture-guild.md"
    assert [t.id for t in p.community.open_todos] == ["ar01"]
    assert "Community: Architecture guild" in render(p)
    other = build_prep(vault, Event("e2", "Guild of nothing", "", "", []), TODAY)
    assert other.community is None


# -- CLI and web ----------------------------------------------------------------------


def test_cli_lists_and_shows_communities(env):
    r = CliRunner().invoke(cli, ["communities"], env={"COLUMNS": "200"})
    assert r.exit_code == 0, r.output
    assert "Architecture guild" in r.output and "Every other" in r.output
    r = CliRunner().invoke(cli, ["community", "architecture-guild"])
    assert r.exit_code == 0, r.output
    assert "## Purpose" in r.output and "warning" not in r.output
    r = CliRunner().invoke(cli, ["actions", "--community", "architecture-guild"])
    assert r.exit_code == 0 and "Draft the ADR template" in r.output


def test_web_dashboard_and_worklog_filter(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        d = c.get("/api/dashboard").json()
        assert d["communities"][0]["stem"] == "architecture-guild"
        pages = c.get("/api/worklog/pages").json()
        assert [p["stem"] for p in pages["communities"]] == ["architecture-guild"]
        r = c.get("/api/worklog", params={"community": "architecture-guild"})
        assert r.status_code == 200
        r = c.get("/api/files", params={"community": "architecture-guild"})
        assert r.status_code == 200 and r.json()["files"] == []
