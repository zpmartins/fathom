"""The status-page engine: initiatives, platforms, people involvement (Task 4)."""

from __future__ import annotations

import json
from datetime import date

import pytest

from fathom.core.actions import scan_actions
from fathom.core.derived import refresh_derived
from fathom.core.registry import builtin_agents_dir, discover_agents
from fathom.core.status_pages import (
    COMMUNITY,
    INITIATIVE,
    KINDS,
    PLATFORM,
    dashboard_data,
    load_portfolio,
    status_check,
    update_overview,
    update_status_blocks,
)
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault

TODAY = date(2026, 12, 4)


def _w(vault: Vault, rel: str, text: str) -> None:
    p = vault.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))


def _r(vault: Vault, rel: str) -> str:
    return (vault.root / rel).read_text(encoding="utf-8")


def _block(text: str, name: str) -> str:
    return text.split(f"<!-- {name}:start -->\n")[1].split(f"\n<!-- {name}:end -->")[0]


def _page(
    kind: str,
    title: str,
    fm: str = "",
    status: str | None = "amber",
    cited: bool = True,
    risk: str = "- Budget slips\n- Other",
    sections: tuple[str, ...] | None = None,
    goal: str | None = "Ship it",
) -> str:
    head = f"---\ntype: {kind}\ntitle: {title}\n"
    if status:
        head += f"status: {status}\nstatus_reason: late\nstatus_date: 2026-12-01\n"
    if goal:
        head += f"goal: {goal}\n"
    head += fm + f"---\n# {title}\n\n"
    body = ""
    for s in sections if sections is not None else KINDS[kind].sections:
        body += f"## {s}\n\n"
        if s == "Status":
            body += "Late, see [[2026-12-01-sync]].\n\n" if cited else "Late.\n\n"
        if s == "Risks and issues":
            body += risk + "\n\n"
    return head + body


def _task(text: str, aid: str, ini: str = "", plat: str = "", done=False, extra=""):
    tags = (f" #initiative/{ini}" if ini else "") + (
        f" #platform/{plat}" if plat else ""
    )
    return f"- [{'x' if done else ' '}] {text}{extra}{tags} ^a-{aid}\n"


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "vault")
    v.root.mkdir()
    return v


@pytest.fixture
def cloud(vault):
    """Billing / CRM / Payments platforms and the cloud-migration initiative."""
    for stem, title in (
        ("billing", "Billing"),
        ("crm", "CRM"),
        ("payments", "Payments"),
    ):
        _w(vault, f"wiki/platforms/{stem}.md", _page("platform", title))
    _w(
        vault,
        "wiki/initiatives/cloud-migration.md",
        _page(
            "initiative",
            "Cloud migration",
            'platforms: ["[[Billing]]", "[[CRM]]", "[[Payments]]"]\n',
        ),
    )
    ini = "cloud-migration"
    _w(
        vault,
        "wiki/tasks.md",
        _task("A1", "a001", ini, "billing", done=True)
        + _task("A2", "a002", ini, "billing")
        + "".join(_task(f"C{n}", f"c00{n}", ini, "crm") for n in (1, 2, 3))
        + "".join(
            _task(f"P{n}", f"p00{n}", ini, "payments", done=True) for n in (1, 2, 3, 4)
        )
        + _task("N1", "n001", ini),
    )
    return vault


def _rows(rows):
    return [(r.platform, r.state, r.done, r.total, r.listed) for r in rows]


# -- declarations -------------------------------------------------------------


def test_kinds_declare_sections_and_blocks():
    assert KINDS == {
        "initiative": INITIATIVE,
        "platform": PLATFORM,
        "community": COMMUNITY,
    }
    assert INITIATIVE.sections == (
        "Status",
        "Goal",
        "Objectives",
        "Scope",
        "People",
        "Recent decisions",
        "Next steps",
        "Risks and issues",
        "Meetings",
        "Network diagram",
    )
    assert PLATFORM.sections == (
        "Status",
        "Goal",
        "Profile",
        "Initiatives",
        "Recent decisions",
        "Next steps",
        "Risks and issues",
        "Open actions",
        "Meetings",
        "Network diagram",
    )
    assert [b for b, _ in INITIATIVE.blocks] == ["scope", "decisions", "meetings", "graph"]
    assert [b for b, _ in PLATFORM.blocks] == [
        "profile",
        "initiatives",
        "actions",
        "decisions",
        "meetings",
        "graph",
    ]
    assert (INITIATIVE.folder, PLATFORM.folder) == ("initiatives", "platforms")
    assert COMMUNITY.sections == (
        "Purpose",
        "Members",
        "Recent decisions",
        "Next steps",
        "Open actions",
        "Meetings",
        "Network diagram",
    )
    assert [b for b, _ in COMMUNITY.blocks] == [
        "members",
        "community-actions",
        "decisions",
        "meetings",
        "graph",
    ]
    assert (COMMUNITY.folder, COMMUNITY.tag) == ("communities", "community")
    assert INITIATIVE.has_status and PLATFORM.has_status
    assert not COMMUNITY.has_status


# -- scope --------------------------------------------------------------------


def test_scope_states_derived(cloud):
    pf = load_portfolio(cloud, TODAY)
    assert _rows(pf.scope("cloud-migration")) == [
        ("billing", "in-progress", 1, 2, True),
        ("crm", "not-started", 0, 3, True),
        ("payments", "closed", 4, 4, True),
    ]
    assert not any(r.explicit for r in pf.scope("cloud-migration"))


def test_scope_order_closed_last_then_title(vault):
    for stem, title in (("zed", "Zed"), ("alpha", "Alpha"), ("mid", "Mid")):
        _w(vault, f"wiki/platforms/{stem}.md", _page("platform", title))
    _w(
        vault,
        "wiki/initiatives/i.md",
        _page("initiative", "I", "platforms: ['[[Zed]]', '[[Mid]]', '[[Alpha]]']\n"),
    )
    _w(vault, "wiki/t.md", _task("Z", "zzzz", "i", "zed", done=True))
    pf = load_portfolio(vault, TODAY)
    assert [r.platform for r in pf.scope("i")] == ["alpha", "mid", "zed"]


def test_explicit_state_wins_and_open_tasks_still_listed(cloud):
    _w(
        cloud,
        "wiki/initiatives/cloud-migration.md",
        _page(
            "initiative",
            "Cloud migration",
            "platforms:\n  - '[[Billing]]'\n  - '[[CRM]]'\n"
            "  - platform: '[[Payments]]'\n    state: closed\n"
            "    topics: [S3]\n    contacts: ['[[Ana Silva]]']\n",
        ),
    )
    with (cloud.root / "wiki/tasks.md").open("a", encoding="utf-8") as f:
        f.write(_task("P5", "p005", "cloud-migration", "payments"))
    pf = load_portfolio(cloud, TODAY)
    row = pf.scope("cloud-migration")[-1]
    assert (row.platform, row.state, row.explicit, row.done, row.total) == (
        "payments",
        "closed",
        True,
        4,
        5,
    )
    assert (row.topics, row.contacts) == (["S3"], ["Ana Silva"])
    update_status_blocks(cloud, pf)
    block = _block(_r(cloud, "wiki/initiatives/cloud-migration.md"), "scope")
    assert "| [[payments]] | closed (set) | 4/5 | S3 | [[Ana Silva]] |" in block
    payments = block.split("### [[payments]]")[1]
    assert "- [ ] P5 — [[tasks#^a-p005]]" in payments


def test_scope_block_lists_done_ticked_and_no_platform_group(cloud):
    update_status_blocks(cloud, load_portfolio(cloud, TODAY))
    block = _block(_r(cloud, "wiki/initiatives/cloud-migration.md"), "scope")
    assert block.startswith(
        "| Platform | State | Tasks | Topics | Contacts |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| [[billing]] | in progress | 1/2 |  |  |\n"
        "| [[crm]] | not started | 0/3 |  |  |\n"
        "| [[payments]] | closed | 4/4 |  |  |\n"
        "\n### [[billing]]\n\n"
        "- [x] A1 — [[tasks#^a-a001]]\n"
        "- [ ] A2 — [[tasks#^a-a002]]\n"
        "\n### [[crm]]\n"
    )
    assert block.endswith("\n### No platform\n\n- [ ] N1 — [[tasks#^a-n001]]")
    payments = block.split("### [[payments]]\n\n")[1].split("\n\n")[0]
    assert payments.splitlines()[0] == "- [x] P1 — [[tasks#^a-p001]]"
    text = _r(cloud, "wiki/initiatives/cloud-migration.md")
    assert "## Scope\n\n<!-- scope:start -->\n| Platform" in text


def test_scope_row_without_tasks_says_none(vault):
    _w(vault, "wiki/platforms/billing.md", _page("platform", "Billing"))
    _w(
        vault,
        "wiki/initiatives/i.md",
        _page("initiative", "I", "platforms: ['[[Billing]]']\n"),
    )
    update_status_blocks(vault, load_portfolio(vault, TODAY))
    block = _block(_r(vault, "wiki/initiatives/i.md"), "scope")
    assert block.endswith("### [[billing]]\n\n- None.")
    assert "No platform" not in block


def test_generated_lines_are_not_scanned_as_actions(cloud):
    before = len(scan_actions(cloud))
    update_status_blocks(cloud, load_portfolio(cloud, TODAY))
    assert len(scan_actions(cloud)) == before


def test_unlisted_platform_tag_shown_and_checked(vault):
    _w(vault, "wiki/platforms/billing.md", _page("platform", "Billing"))
    _w(
        vault,
        "wiki/initiatives/cloud-migration.md",
        _page("initiative", "Cloud migration", "platforms: ['[[Billing]]']\n"),
    )
    _w(vault, "wiki/t.md", _task("C1", "c001", "cloud-migration", "crm"))
    pf = load_portfolio(vault, TODAY)
    assert _rows(pf.scope("cloud-migration")) == [
        ("billing", "not-started", 0, 0, True),
        ("crm", "not-started", 0, 1, False),
    ]
    update_status_blocks(vault, pf)
    block = _block(_r(vault, "wiki/initiatives/cloud-migration.md"), "scope")
    assert "| [[crm]] | not started | 0/1 |  |  |" in block
    assert "### [[crm]]\n\n- [ ] C1 — [[t#^a-c001]]" in block
    assert status_check(vault, "cloud-migration") == [
        "task tagged [[crm]] but crm is not in platforms"
    ]


# -- platform pages -----------------------------------------------------------

_BILLING_FM = (
    "team:\n"
    "  - {person: '[[Ana Silva]]', role: Product owner}\n"
    "  - {person: '[[Bruno]]'}\n"
    "functional_design: ['[[Billing FD]]', 'https://wiki/fd']\n"
    "technologies: [Postgres, Kafka]\n"
    "repositories: ['git@host:billing']\n"
    "connects_to: ['[[Payments]]']\n"
)


@pytest.fixture
def billing(cloud):
    _w(cloud, "wiki/platforms/billing.md", _page("platform", "Billing", _BILLING_FM))
    _w(
        cloud,
        "wiki/platforms/crm.md",
        _page("platform", "CRM", "connects_to: ['[[Billing]]', '[[CRM]]']\n"),
    )
    _w(
        cloud,
        "wiki/initiatives/old.md",
        _page(
            "initiative",
            "Old migration",
            "phase: closed\nplatforms: ['[[Billing]]']\n",
            status="green",
        ),
    )
    _w(cloud, "wiki/more.md", _task("X1", "x001", plat="billing"))
    return cloud


def test_platform_profile_and_initiatives_blocks(billing):
    update_status_blocks(billing, load_portfolio(billing, TODAY))
    text = _r(billing, "wiki/platforms/billing.md")
    assert _block(text, "profile") == (
        "**Team:**\n\n"
        "- [[Ana Silva]] — Product owner\n"
        "- [[Bruno]]\n\n"
        "**Functional design:**\n\n"
        "- [[Billing FD]]\n"
        "- https://wiki/fd\n\n"
        "**Technologies:**\n\n"
        "- Postgres\n"
        "- Kafka\n\n"
        "**Repositories:**\n\n"
        "- git@host:billing\n\n"
        "**Connects to:**\n\n"
        "- [[payments]]\n\n"
        "**Connected from:**\n\n"
        "- [[crm]]"
    )
    assert _block(text, "initiatives") == (
        "- [[cloud-migration]] — amber — in progress 1/2\n\n"
        "**Closed:**\n\n"
        "- [[old]] — green — not started 0/0"
    )
    assert "## Profile\n\n<!-- profile:start -->" in text
    assert "## Initiatives\n\n<!-- initiatives:start -->" in text
    crm = _r(billing, "wiki/platforms/crm.md")
    assert _block(crm, "profile") == "**Connects to:**\n\n- [[billing]]"
    assert _block(crm, "initiatives") == (
        "- [[cloud-migration]] — amber — not started 0/3"
    )


def test_empty_profile_and_initiatives_say_none(vault):
    _w(vault, "wiki/platforms/lone.md", _page("platform", "Lone", status=None))
    update_status_blocks(vault, load_portfolio(vault, TODAY))
    text = _r(vault, "wiki/platforms/lone.md")
    assert _block(text, "profile") == "None."
    assert _block(text, "initiatives") == "None."
    assert _block(text, "actions") == "- (none)"


def test_platform_actions_grouped_by_initiative(billing):
    update_status_blocks(billing, load_portfolio(billing, TODAY))
    text = _r(billing, "wiki/platforms/billing.md")
    assert _block(text, "actions") == (
        "### [[cloud-migration]]\n\n"
        "- [ ] A2 — [[tasks#^a-a002]]\n\n"
        "### No initiative\n\n"
        "- [ ] X1 — [[more#^a-x001]]"
    )
    assert "## Open actions\n\n<!-- actions:start -->" in text
    for heading in PLATFORM.sections:
        assert text.count(f"## {heading}\n") == 1, heading


def test_platform_status_shown_with_text_in_initiatives_block(billing):
    _w(
        billing,
        "wiki/initiatives/nostat.md",
        _page("initiative", "Nostat", "platforms: ['[[Billing]]']\n", status=None),
    )
    update_status_blocks(billing, load_portfolio(billing, TODAY))
    block = _block(_r(billing, "wiki/platforms/billing.md"), "initiatives")
    assert "- [[nostat]] — no status — not started 0/0" in block


# -- people -------------------------------------------------------------------


def test_people_involvement_block(billing):
    _w(
        billing,
        "wiki/initiatives/cloud-migration.md",
        _page(
            "initiative",
            "Cloud migration",
            "platforms:\n"
            "  - platform: '[[Billing]]'\n    contacts: ['[[Ana Silva]]']\n"
            "  - '[[CRM]]'\n",
        ),
    )
    with (billing.root / "wiki/tasks.md").open("a", encoding="utf-8") as f:
        f.write(
            _task(
                "Mine", "m001", "cloud-migration", "billing", extra=" 👤 [[Ana Silva]]"
            )
        )
        f.write(_task("Plat", "m002", plat="crm", extra=" 👤 [[Ana Silva]]"))
        f.write(_task("Shut", "m003", plat="crm", done=True, extra=" 👤 [[Ana Silva]]"))
    ana = "---\ntype: person\ntitle: Ana Silva\n---\n# Ana Silva\n\nNotes.\n"
    bob = "---\ntype: person\ntitle: Bob\n---\n# Bob\n\nNotes.\n"
    _w(billing, "wiki/people/ana-silva.md", ana)
    _w(billing, "wiki/people/bob.md", bob)
    update_status_blocks(billing, load_portfolio(billing, TODAY))
    text = _r(billing, "wiki/people/ana-silva.md")
    assert text.startswith(ana)
    assert text.count("## Involved in") == 1
    assert _block(text, "involvement") == (
        "**Platforms:**\n\n"
        "- [[billing]] — Product owner\n\n"
        "**Initiatives:**\n\n"
        "- [[cloud-migration]] (contact for [[billing]])\n\n"
        "**Open tasks:**\n\n"
        "- [[cloud-migration]]: 1\n"
        "- [[crm]]: 1"
    )
    assert _r(billing, "wiki/people/bob.md") == bob
    # an existing block for a person with no involvement becomes "None."
    _w(
        billing,
        "wiki/people/bob.md",
        bob + "\n## Involved in\n\n<!-- involvement:start -->\nold\n"
        "<!-- involvement:end -->\n",
    )
    update_status_blocks(billing, load_portfolio(billing, TODAY))
    assert _block(_r(billing, "wiki/people/bob.md"), "involvement") == "None."


# -- meetings -----------------------------------------------------------------


def test_meetings_block_from_initiatives_and_platforms_fields(cloud):
    _w(
        cloud,
        "wiki/meetings/a.md",
        '---\ndate: 2026-11-01\ninitiatives: ["[[Cloud migration]]"]\n---\n',
    )
    _w(
        cloud,
        "wiki/meetings/b.md",
        "---\ndate: 2026-12-01\ninitiatives: [cloud-migration]\n"
        "platforms: ['[[Billing]]']\n---\n",
    )
    _w(cloud, "wiki/meetings/c.md", "---\ninitiatives: [cloud-migration]\n---\n")
    _w(cloud, "wiki/meetings/d.md", "---\ndate: 2026-12-02\ninitiatives: [x]\n---\n")
    pf = load_portfolio(cloud, TODAY)
    changed = update_status_blocks(cloud, pf)
    assert cloud.root / "wiki/initiatives/cloud-migration.md" in changed
    ini = _r(cloud, "wiki/initiatives/cloud-migration.md")
    assert (
        _block(ini, "meetings") == "- [[b]] (2026-12-01)\n- [[a]] (2026-11-01)\n- [[c]]"
    )
    assert _block(_r(cloud, "wiki/platforms/billing.md"), "meetings") == (
        "- [[b]] (2026-12-01)"
    )
    assert _block(_r(cloud, "wiki/platforms/crm.md"), "meetings") == "- (none)"
    assert update_status_blocks(cloud, load_portfolio(cloud, TODAY)) == []


# -- hand edits and malformed markers ----------------------------------------


def test_blocks_preserve_outside_bytes(billing):
    _w(billing, "wiki/people/ana.md", "---\ntitle: Ana Silva\n---\n# Ana\n\nHand.")
    pages = [
        "wiki/initiatives/cloud-migration.md",
        "wiki/platforms/billing.md",
        "wiki/people/ana.md",
    ]
    update_status_blocks(billing, load_portfolio(billing, TODAY))
    names = ["scope", "meetings", "profile", "initiatives", "actions", "involvement"]

    def outside(t: str) -> str:
        for n in names:
            if f"<!-- {n}:start -->" in t:
                a, rest = t.split(f"<!-- {n}:start -->", 1)
                t = a + "@@" + rest.split(f"<!-- {n}:end -->", 1)[1]
        return t

    edited = {}
    for rel in pages:
        t = _r(billing, rel).replace("# ", "#  ", 1) + "\nTrailing hand note.\n"
        _w(billing, rel, t)
        edited[rel] = t
    with (billing.root / "wiki/tasks.md").open("a", encoding="utf-8") as f:
        f.write(
            _task(
                "New", "nnnn", "cloud-migration", "billing", extra=" 👤 [[Ana Silva]]"
            )
        )
    update_status_blocks(billing, load_portfolio(billing, TODAY))
    for rel in pages:
        after = _r(billing, rel)
        assert outside(after) == outside(edited[rel]), rel
        assert after != edited[rel], rel


def test_malformed_markers_skip_the_whole_page(cloud):
    good = _r(cloud, "wiki/initiatives/cloud-migration.md")
    bad = good + "<!-- meetings:start -->\nno end\n"
    _w(cloud, "wiki/initiatives/cloud-migration.md", bad)
    changed = update_status_blocks(cloud, load_portfolio(cloud, TODAY))
    assert cloud.root / "wiki/initiatives/cloud-migration.md" not in changed
    assert _r(cloud, "wiki/initiatives/cloud-migration.md") == bad
    assert "<!-- profile:start -->" in _r(cloud, "wiki/platforms/billing.md")


# -- portfolio (overview) -----------------------------------------------------


def test_overview_two_tables_columns_and_closed_excluded(billing):
    _w(
        billing,
        "wiki/initiatives/red.md",
        _page("initiative", "Red one", status="red", risk="- A | B"),
    )
    _w(billing, "wiki/initiatives/none.md", _page("initiative", "None", status=None))
    _w(
        billing,
        "wiki/initiatives/alpha.md",
        _page(
            "initiative", "Alpha", "milestones:\n  - {name: Soon, date: 2026-12-20}\n"
        ),
    )
    _w(billing, "wiki/initiatives/zed.md", _page("initiative", "Zed", status="green"))
    _w(billing, "wiki/overview.md", "# Overview\n\nIntro.\n")
    pf = load_portfolio(billing, TODAY)
    assert update_overview(billing, pf) is True
    assert update_overview(billing, pf) is False
    text = _r(billing, "wiki/overview.md")
    assert text.startswith("# Overview\n\nIntro.\n")
    ini = _block(text, "portfolio-initiatives").splitlines()
    assert ini[0] == (
        "| Initiative | Status | Trend | Platforms (done/in progress/not started) "
        "| Next milestone | Top risk | Updated |"
    )
    names = [r.split("|")[1].strip() for r in ini[2:]]
    assert names == [
        "[[red]]",
        "[[alpha]]",
        "[[cloud-migration]]",
        "[[zed]]",
        "[[none]]",
    ]
    assert "[[old]]" not in text
    assert (
        "| [[cloud-migration]] | amber |  | 1/1/1 |  | Budget slips | 2026-12-01 |"
        in ini
    )
    assert "A \\| B" in ini[2]
    assert "| Soon (2026-12-20) |" in ini[3]
    plat = _block(text, "portfolio-platforms").splitlines()
    assert plat[0] == (
        "| Platform | Status | Trend | Team | Active initiatives | Top risk | Updated |"
    )
    assert "| [[billing]] | amber |  | 2 | 1 | Budget slips | 2026-12-01 |" in plat
    assert "## Initiatives\n\n<!-- portfolio-initiatives:start -->" in text
    assert "## Platforms\n\n<!-- portfolio-platforms:start -->" in text


def test_overview_inserts_under_existing_headings(vault):
    _w(vault, "wiki/initiatives/i.md", _page("initiative", "I"))
    _w(
        vault,
        "wiki/overview.md",
        "# Overview\n\n## Initiatives\n\n## Platforms\n\n## Notes\n\nHand.\n",
    )
    assert update_overview(vault, load_portfolio(vault, TODAY)) is True
    text = _r(vault, "wiki/overview.md")
    assert text.count("## Initiatives") == 1 and text.count("## Platforms") == 1
    assert text.startswith(
        "# Overview\n\n## Initiatives\n\n<!-- portfolio-initiatives:start -->\n"
        "| Initiative"
    )
    # a table new to an existing overview goes right after the one before it,
    # above the owner's own sections
    assert "<!-- portfolio-platforms:end -->\n\n## Communities\n\n" in text
    assert text.endswith("<!-- portfolio-communities:end -->\n\n## Notes\n\nHand.\n")


def test_load_portfolio_fields(vault):
    ms = (
        "milestones:\n  - {name: Old, date: 2026-01-01}\n"
        "  - {name: Late, date: 2027-03-01}\n  - {name: Soon, date: 2026-12-04}\n"
        "trend: down\n"
    )
    _w(vault, "wiki/initiatives/atlas.md", _page("initiative", "Atlas", ms))
    _w(vault, "wiki/initiatives/bad.md", _page("initiative", "Bad", "phase: later\n"))
    _w(vault, "wiki/initiatives/blank.md", _page("initiative", "Blank", 'phase: ""\n'))
    pf = load_portfolio(vault, TODAY)
    p = next(i for i in pf.initiatives if i.stem == "atlas")
    assert (p.kind, p.stem, p.title, p.status, p.trend, p.goal) == (
        "initiative",
        "atlas",
        "Atlas",
        "amber",
        "down",
        "Ship it",
    )
    assert p.next_milestone == "Soon (2026-12-04)"
    assert p.top_risk == "Budget slips"
    assert p.status_date == "2026-12-01"
    assert p.path == "wiki/initiatives/atlas.md"
    assert p.phase == "active"
    assert next(i for i in pf.initiatives if i.stem == "bad").phase == "active"
    assert next(i for i in pf.initiatives if i.stem == "blank").phase == "active"
    assert status_check(vault, "blank") == []
    assert status_check(vault, "bad") == ["invalid phase 'later'"]


# -- status_check ---------------------------------------------------------------


def test_status_check_clean_and_cited(cloud):
    assert status_check(cloud, "cloud-migration") == []
    assert status_check(cloud, "Billing") == []
    assert status_check(cloud, "wiki/platforms/crm.md") == []
    assert status_check(cloud, "/vault/wiki/initiatives/cloud-migration.md") == []
    _w(cloud, "wiki/platforms/crm.md", _page("platform", "CRM", cited=False))
    assert status_check(cloud, "crm") == ["status has no cited source"]


def test_status_check_rules(vault):
    _w(vault, "wiki/platforms/billing.md", _page("platform", "Billing"))
    # both kinds
    _w(
        vault,
        "wiki/initiatives/b1.md",
        _page(
            "initiative",
            "B1",
            status="blue",
            goal=None,
            sections=INITIATIVE.sections[:-1],
        ),
    )
    assert status_check(vault, "b1") == [
        "status must be green, amber or red (got blue)",
        "missing section: ## Network diagram",
        "goal is missing",
    ]
    _w(vault, "wiki/initiatives/bare.md", "# Bare\n")
    probs = status_check(vault, "bare")
    assert "status_reason is missing" in probs
    assert "status_date is missing" in probs
    assert "status must be green, amber or red (got nothing)" in probs
    # initiative
    _w(
        vault,
        "wiki/initiatives/i.md",
        _page(
            "initiative",
            "I",
            "phase: someday\nplatforms:\n  - '[[Billing]]'\n  - '[[Ghost]]'\n"
            "  - {platform: '[[Billing]]', state: maybe}\n  - {topics: [x]}\n",
        ),
    )
    _w(
        vault,
        "wiki/t.md",
        _task("T", "tttt", "i", "crm") + _task("U", "uuuu", "i", "CRM"),
    )
    assert status_check(vault, "i") == [
        "invalid phase 'someday'",
        "platforms entry [[Ghost]] has no platform page",
        "invalid state 'maybe' for [[Billing]]",
        "platforms entry has no platform",
        "task tagged [[crm]] but crm is not in platforms",
    ]
    # platform
    _w(
        vault,
        "wiki/platforms/p.md",
        _page(
            "platform",
            "P",
            "team:\n  - {person: '[[Ana]]'}\n  - {role: Lead}\n  - '[[Bob]]'\n"
            "connects_to: ['[[P]]', '[[Nowhere]]', '[[Billing]]', {x: y}, 3]\n"
            "technologies: [Billing, Postgres]\n",
        ),
    )
    assert status_check(vault, "p") == [
        "team entry [[Ana]] has no role",
        "team entry has no person",
        "team entry [[Bob]] has no role",
        "platform lists itself in connects_to",
        "connects_to [[Nowhere]] has no platform page",
        "connects_to entry is not a link",
        "connects_to entry is not a link",
        "technology 'Billing' has the same name as platform [[billing]]",
    ]
    # wiki-wide: shared stem
    _w(
        vault,
        "wiki/initiatives/billing.md",
        _page("initiative", "Billing work", goal=None),
    )
    both = status_check(vault, "billing")
    assert "goal is missing" in both  # from the initiative page
    assert (
        both.count(
            "pages of two kinds (initiative, platform, community) share the stem billing"
        )
        == 1
    )
    assert "goal is missing" not in status_check(vault, "wiki/platforms/billing.md")
    assert (
        "pages of two kinds (initiative, platform, community) share the stem billing"
        in status_check(vault, "wiki/platforms/billing.md")
    )
    assert (
        "pages of two kinds (initiative, platform, community) share the stem billing"
        in status_check(vault, "wiki/initiatives/billing.md")
    )
    assert status_check(vault, "nope") == [
        "no initiative, platform or community page named nope"
    ]


# -- dashboard ------------------------------------------------------------------


def test_dashboard_data_shape_and_deterministic(billing):
    _w(billing, "wiki/people/ana-silva.md", "---\ntitle: Ana Silva\n---\n# Ana\n")
    d1 = dashboard_data(billing, TODAY)
    d2 = dashboard_data(billing, TODAY)
    assert json.dumps(d1, sort_keys=True) == json.dumps(d2, sort_keys=True)
    assert set(d1) == {"initiatives", "platforms", "communities", "people"}
    assert [i["stem"] for i in d1["initiatives"]] == ["cloud-migration"]
    ini = d1["initiatives"][0]
    assert ini["path"] == "wiki/initiatives/cloud-migration.md"
    assert (ini["status"], ini["goal"]) == ("amber", "Ship it")
    assert [
        (r["platform"], r["state"], r["done"], r["total"]) for r in ini["scope"]
    ] == [
        ("billing", "in-progress", 1, 2),
        ("crm", "not-started", 0, 3),
        ("payments", "closed", 4, 4),
    ]
    billing_row = ini["scope"][0]
    assert [t["id"] for t in billing_row["tasks"]["done"]] == ["a001"]
    assert [t["id"] for t in billing_row["tasks"]["open"]] == ["a002"]
    assert [t["id"] for t in ini["no_platform"]["open"]] == ["n001"]
    plats = {p["stem"]: p for p in d1["platforms"]}
    assert [p["stem"] for p in d1["platforms"]] == ["billing", "crm", "payments"]
    b = plats["billing"]
    assert b["team"] == [
        {"person": "Ana Silva", "role": "Product owner"},
        {"person": "Bruno", "role": None},
    ]
    assert b["technologies"] == ["Postgres", "Kafka"]
    assert [(i["stem"], i["state"], i["phase"]) for i in b["initiatives"]] == [
        ("cloud-migration", "in-progress", "active"),
        ("old", "not-started", "closed"),
    ]
    assert b["open_tasks"] == 2
    (ana,) = d1["people"]
    assert ana["stem"] == "ana-silva"
    assert ana["platforms"] == [
        {
            "stem": "billing",
            "title": "Billing",
            "path": "wiki/platforms/billing.md",
            "role": "Product owner",
        }
    ]


# -- derived, tool, agent -------------------------------------------------------


def test_refresh_derived_runs_both_kinds_and_warns_malformed_scope(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    _w(v, "wiki/platforms/billing.md", _page("platform", "Billing"))
    bad = _page("initiative", "I", "platforms: ['[[Billing]]']\n") + (
        "<!-- scope:start -->\nno end\n"
    )
    _w(v, "wiki/initiatives/i.md", bad)
    _w(v, "wiki/people/ana.md", "# Ana\n<!-- involvement:end -->\n")
    w = refresh_derived(
        v, {"wiki/initiatives/i.md", "wiki/platforms/billing.md"}, TODAY
    )
    assert "[[i]]: malformed scope block markers; not regenerated" in w
    assert "[[ana]]: malformed involvement block markers; not regenerated" in w
    assert _r(v, "wiki/initiatives/i.md") == bad
    billing = _r(v, "wiki/platforms/billing.md")
    for name in ("profile", "initiatives", "actions", "meetings", "graph"):
        assert f"<!-- {name}:start -->" in billing, name
    overview = _r(v, "wiki/overview.md")
    assert "<!-- portfolio-initiatives:start -->" in overview
    assert "| [[billing]] | amber |" in overview
    assert "<!-- portfolio:start -->" not in overview


def test_tool_and_agents(vault):
    _w(vault, "wiki/initiatives/atlas.md", _page("initiative", "Atlas", cited=False))
    tool = make_core_tools(vault)["status_check"]
    assert "status has no cited source" in tool.invoke({"page": "atlas"})
    _w(vault, "wiki/initiatives/atlas.md", _page("initiative", "Atlas"))
    assert tool.invoke({"page": "atlas"}) == "OK."
    result = discover_agents([builtin_agents_dir()])
    assert {"initiatives", "platforms"} <= {s.name for s in result.agents}


def test_refresh_derived_twice_changes_nothing(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    for stem, title, fm in (
        ("billing", "Billing", _BILLING_FM),
        ("crm", "CRM", "connects_to: ['[[Billing]]']\n"),
        ("payments", "Payments", ""),
    ):
        _w(v, f"wiki/platforms/{stem}.md", _page("platform", title, fm))
    _w(
        v,
        "wiki/initiatives/cloud-migration.md",
        _page(
            "initiative",
            "Cloud migration",
            "platforms:\n"
            "  - platform: '[[Billing]]'\n    contacts: ['[[Ana Silva]]']\n"
            "  - '[[CRM]]'\n  - {platform: '[[Payments]]', state: closed}\n",
        ),
    )
    _w(
        v,
        "wiki/people/ana-silva.md",
        "---\ntype: person\ntitle: Ana Silva\n---\n# Ana\n",
    )
    _w(
        v,
        "wiki/tasks.md",
        _task("A1", "a001", "cloud-migration", "billing", done=True)
        + _task("A2", "a002", "cloud-migration", "billing", extra=" 👤 [[Ana Silva]]")
        + _task("C1", "c001", "cloud-migration", "crm")
        + _task("N1", "n001", "cloud-migration"),
    )
    _w(
        v,
        "wiki/meetings/2026-12-01-sync.md",
        "---\ntype: meeting\ndate: 2026-12-01\ninitiatives: ['[[cloud-migration]]']\n"
        "platforms: ['[[Billing]]']\n---\n# Sync\n",
    )
    changed = {
        p.relative_to(v.root).as_posix() for p in (v.root / "wiki").rglob("*.md")
    }
    refresh_derived(v, changed, TODAY)

    def snapshot() -> dict[str, bytes]:
        return {
            p.relative_to(v.root).as_posix(): p.read_bytes()
            for p in v.root.rglob("*")
            if p.is_file() and ".git" not in p.relative_to(v.root).parts
        }

    first = snapshot()
    assert "<!-- involvement:start -->" in first["wiki/people/ana-silva.md"].decode()
    refresh_derived(v, changed, TODAY)
    second = snapshot()
    assert [k for k in first if first[k] != second.get(k)] == []
    assert set(first) == set(second)


def test_person_links_resolve_to_people_page_stems(billing):
    _w(
        billing,
        "wiki/initiatives/cloud-migration.md",
        _page(
            "initiative",
            "Cloud migration",
            "platforms:\n  - platform: '[[Billing]]'\n    contacts: ['[[Ana Silva]]']\n",
        ),
    )
    _w(billing, "wiki/people/ana-silva.md", "---\ntitle: Ana Silva\n---\n# Ana\n")
    update_status_blocks(billing, load_portfolio(billing, TODAY))
    profile = _block(_r(billing, "wiki/platforms/billing.md"), "profile")
    assert "- [[ana-silva]] — Product owner" in profile
    assert "- [[Bruno]]" in profile  # no people page: kept as written
    scope = _block(_r(billing, "wiki/initiatives/cloud-migration.md"), "scope")
    assert "| [[billing]] | in progress | 1/2 |  | [[ana-silva]] |" in scope
    assert "[[Ana Silva]]" not in profile + scope
    assert update_status_blocks(billing, load_portfolio(billing, TODAY)) == []
