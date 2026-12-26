"""Phase 1B acceptance: one test per criterion in F-003, F-004, F-005, F-006, F-009, F-010.

Each docstring quotes the spec line it proves. Everything runs offline with the
scripted chat model and ``KeywordEmbeddings``; what needs a real model is in
``tests/live`` (R4, R11). Not covered here, by design: F-004's web UI
(Phase 2), F-003's ``--event``, F-006's weekly review (Phase 1C) and F-006's
"decisions" criterion (agent prose, no automatic check; it stays open).
"""

from __future__ import annotations

import json
import shutil
import time
from datetime import date, datetime

import pytest
from langchain_core.messages import AIMessage

# Fixtures and helpers shared with the earlier tests.
from test_meetings import CAP_LINES, STEM, _capture, _page
from test_search_indexer import PAGES, make
from test_session import call, fathom_env, task, tool_messages  # noqa: F401

from fathom.core import models
from fathom.core.actions import regenerate_actions, scan_actions, set_action_done
from fathom.core.capture import Capture, CaptureSealed
from fathom.core.contacts import duplicate_candidates
from fathom.core.derived import refresh_derived
from fathom.core.graph import build_graph, update_status_diagrams, write_graph
from fathom.core.meetings import meeting_gaps, read_transcript
from fathom.core.search.keyword import keyword_search
from fathom.core.search.store import SqliteVecStore  # noqa: F401
from fathom.core.session import FathomSession
from fathom.core.status_pages import dashboard_data
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault

TODAY = date(2026, 12, 4)


def script(env, *msgs: AIMessage) -> None:
    env.model.script.extend(msgs)


def _w(vault: Vault, rel: str, text: str) -> None:
    p = vault.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def wiki(tmp_path) -> Vault:
    root = tmp_path / "vault"
    for rel, text in PAGES.items():
        _w(Vault(root), rel, text)
    return Vault(root)


@pytest.fixture
def plain(tmp_path) -> Vault:
    v = Vault(tmp_path / "vault")
    v.init()
    return v


# ======================================================================
# F-010 Vector search
# ======================================================================


def test_f010_reindex_from_scratch_gives_same_results(wiki):
    """Deleting `.index/` and running `fathom reindex` gives the same search results."""
    fake = models.EMBEDDINGS_OVERRIDE("embedding")
    first = make(wiki, fake)
    assert first.sync().error is None
    before = [h.path for h in first.search("budget").hits]
    first.store.close()
    shutil.rmtree(wiki.root / ".index")
    second = make(wiki, fake)
    assert second.sync().error is None
    assert before and [h.path for h in second.search("budget").hits] == before


def test_f010_synonym_query_finds_page_grep_would_not(wiki):
    """A query phrased with synonyms finds the relevant page, while plain grep would not."""
    idx = make(wiki, models.EMBEDDINGS_OVERRIDE("embedding"))
    assert idx.sync().error is None
    result = idx.search("budget cut")
    assert result.mode == "hybrid" and result.hits[0].stem == "funding-reduction"
    assert keyword_search(wiki, "budget cut", 10) == []


def test_f010_editing_one_page_reembeds_only_that_page(wiki):
    """Editing one page re-embeds only that page's chunks."""
    fake = models.EMBEDDINGS_OVERRIDE("embedding")
    idx = make(wiki, fake)
    assert idx.sync().error is None
    page = wiki.root / "wiki/funding-reduction.md"
    page.write_text(page.read_text().replace("Team shrinks.", "Team shrinks a lot."))
    fake.calls.clear()
    report = idx.sync()
    texts = [t for batch in fake.calls for t in batch]
    assert report.files_indexed == 1 and report.chunks_embedded == 1
    assert texts and all("Team shrinks a lot" in t for t in texts)


# Search with the real embedding model: live check R11 (tests/live).



# ======================================================================
# F-005 Contacts and network
# ======================================================================

ATTENDEES = {
    "ana-silva": "Ana Silva",
    "joao-costa": "João Costa",
    "rui-melo": "Rui Melo",
}


def _person_page(title: str) -> str:
    return (
        f"---\ntype: person\ntitle: {title}\n"
        f'met_at: ["[[{STEM}]]"]\n---\n# {title}\n\nMet at the Atlas steering.\n'
    )


def test_f005_meeting_with_three_attendees_creates_three_linked_people(fathom_env):  # noqa: F811
    """A meeting with three attendees creates or updates three people pages, each with a `met_at` link to the meeting."""
    vault = Vault(fathom_env.vault)
    _w(
        vault,
        f"wiki/meetings/{STEM}.md",
        "---\ntype: meeting\ntitle: Atlas steering\ndate: 2026-12-04\n"
        'attendees: ["[[Ana Silva]]", "[[João Costa]]", "[[Rui Melo]]"]\n---\n# Atlas steering\n',
    )
    vault.commit("seed meeting")
    writes = [
        call(
            "write_file",
            {"file_path": f"/vault/wiki/people/{stem}.md", "content": _person_page(t)},
            f"w{i}",
        )
        for i, (stem, t) in enumerate(ATTENDEES.items())
    ]
    script(
        fathom_env,
        task(f"Update the people pages for [[{STEM}]]", "t1", "contacts"),
        *writes,
        AIMessage("Three people pages written."),
        AIMessage("Done."),
    )
    with FathomSession() as s:
        s.send("t-people", f"Update the people pages for the meeting [[{STEM}]]")
    g = build_graph(vault)
    for stem in ATTENDEES:
        text = (vault.root / f"wiki/people/{stem}.md").read_text(encoding="utf-8")
        assert f'met_at: ["[[{STEM}]]"]' in text
        assert any(
            d["kind"] == "met_at" for d in (g.get_edge_data(stem, STEM) or {}).values()
        )


def test_f005_similar_contacts_are_proposed_not_merged(fathom_env):  # noqa: F811
    """ "Ana Silva" and "A. Silva" with the same email address are proposed as a merge, and are not merged automatically."""
    vault = Vault(fathom_env.vault)
    for stem, title in (("ana-silva", "Ana Silva"), ("a-silva", "A. Silva")):
        _w(
            vault,
            f"wiki/people/{stem}.md",
            f"---\ntype: person\ntitle: {title}\nemail: ana@x.pt\n---\n# {title}\n",
        )
    vault.commit("seed people")
    found = duplicate_candidates(vault)
    assert [(c.a, c.b) for c in found] == [("a-silva", "ana-silva")]
    question = "Merge [[a-silva]] into [[ana-silva]]?"
    script(
        fathom_env,
        task("Check for duplicate people", "t1", "contacts"),
        call("find_duplicates", {}, "f1"),
        AIMessage(f"## Questions\n- {question}"),
        call("ask_user", {"questions": [question]}, "a1"),
    )
    before = {p: p.read_bytes() for p in (vault.root / "wiki/people").glob("*.md")}
    with FathomSession() as s:
        res = s.send("t-dup", "Any duplicate people?")
    assert res.interrupt and res.interrupt.payload["questions"] == [question]
    assert {
        p: p.read_bytes() for p in (vault.root / "wiki/people").glob("*.md")
    } == before


# ======================================================================
# F-004 Action items
# ======================================================================

LINE = (
    "- [ ] Send revised budget 👤 [[Ana Silva]] 📅 2026-12-12 #initiative/atlas ^a-7f3k"
)


def test_f004_ticking_changes_exactly_its_source_line_and_regenerates(plain):
    """Ticking an item changes exactly its source line and regenerates `actions.md`.

    Core level only: the web UI that offers the tick is Phase 2.
    """
    _w(plain, "wiki/m.md", f"# M\nintro\n{LINE}\n- [ ] Other ^a-zzzz\n")
    regenerate_actions(plain, TODAY)
    before = (plain.root / "wiki/m.md").read_text(encoding="utf-8").splitlines()
    set_action_done(plain, "7f3k")
    after = (plain.root / "wiki/m.md").read_text(encoding="utf-8").splitlines()
    changed = [i for i, (a, b) in enumerate(zip(before, after, strict=True)) if a != b]
    assert changed == [2] and after[2] == LINE.replace("[ ]", "[x]", 1)
    refresh_derived(plain, {"wiki/m.md"}, TODAY)
    assert "Send revised budget" not in (plain.root / "wiki/actions.md").read_text(
        encoding="utf-8"
    )


def test_f004_unowned_or_undated_items_need_attention(plain):
    """An item with no owner or due date appears in the "needs attention" group."""
    _w(
        plain,
        "wiki/m.md",
        "- [ ] No owner 📅 2026-12-20 ^a-aaaa\n- [ ] No date 👤 [[Ana]] ^a-bbbb\n"
        "- [ ] Fine 👤 [[Ana]] 📅 2026-12-20 ^a-cccc\n",
    )
    regenerate_actions(plain, TODAY)
    text = (plain.root / "wiki/actions.md").read_text(encoding="utf-8")
    attention = text.split("## Needs attention")[1].split("\n## ")[0]
    assert "No owner" in attention and "No date" in attention
    assert "Fine" not in attention
    assert len(scan_actions(plain)) == 3


def test_f004_hand_edits_to_actions_md_are_detected(plain):
    """Hand-edits to `actions.md` are detected and the user is warned that the file is generated."""
    _w(plain, "wiki/m.md", f"{LINE}\n")
    refresh_derived(plain, {"wiki/m.md"}, TODAY)
    page = plain.root / "wiki/actions.md"
    page.write_text(page.read_text(encoding="utf-8") + "\nmine\n", encoding="utf-8")
    warnings = refresh_derived(plain, {"wiki/m.md"}, TODAY)
    assert any("edited by hand" in w for w in warnings)


# ======================================================================
# F-003 Live meeting capture
# ======================================================================


def test_f003_each_comment_is_written_within_50ms(plain):
    """Typing comments never waits on the network or an LLM; each comment is written to disk within 50 ms."""
    cap = Capture.start(plain, "Sync", now=datetime(2026, 12, 4, 14, 0))
    worst = 0.0
    for i in range(100):
        start = time.perf_counter()
        cap.append(f"line {i}", now=datetime(2026, 12, 4, 14, 0, 1))
        worst = max(worst, time.perf_counter() - start)
    assert worst < 0.05
    assert cap.path.read_text(encoding="utf-8").count("- [14:00:01] line ") == 100


def test_f003_sealed_capture_is_never_modified(fathom_env):  # noqa: F811
    """After the meeting is sealed, the capture file is never modified again."""
    vault = Vault(fathom_env.vault)
    cap = Capture.start(vault, "Sync", now=datetime(2026, 12, 4, 14, 0))
    cap.append("a", now=datetime(2026, 12, 4, 14, 0, 1))
    cap.seal()
    vault.commit("fathom: meeting capture Sync")
    before = (cap.path.read_bytes(), cap.path.stat().st_mtime_ns)
    script(
        fathom_env,
        call(
            "write_file",
            {"file_path": vault.virtual_path(cap.path), "content": "x"},
            "w1",
        ),
        AIMessage("ok"),
    )
    with FathomSession() as s:
        s.send("t-seal", "change the capture")
    assert (cap.path.read_bytes(), cap.path.stat().st_mtime_ns) == before
    assert cap.path.stat().st_mode & 0o777 == 0o444
    assert "Blocked by approval policy" in tool_messages(fathom_env.model)[0].content
    with pytest.raises(CaptureSealed):
        cap.append("late")


def test_f003_transcript_statements_are_attributed_and_confirmed(plain):
    """With a speaker-labelled transcript, statements are attributed and marked *confirmed*.

    Proves that `read_transcript` reads the speakers and that `meeting_gaps`
    accepts notes attributed and marked `(confirmed)` from them. The page is
    built by hand; no agent is run.
    """
    _capture(plain)
    vtt = plain.root / "raw/meetings/t.transcript.vtt"
    vtt.write_text(
        "WEBVTT\n\n00:01:05.000 --> 00:01:09.000\n"
        "<v Ana Silva>the cut delays the rollout</v>\n",
        encoding="utf-8",
    )
    tool = make_core_tools(plain)["read_transcript"]
    assert "Ana Silva" in tool.invoke({"path": "/vault/raw/meetings/t.transcript.vtt"})
    lines = [f"- [[{u.speaker}]]: {u.text} (confirmed)" for u in read_transcript(vtt)]
    _w(
        plain,
        f"wiki/meetings/{STEM}.md",
        _page("\n".join(lines), "", "\n".join(CAP_LINES)),
    )
    assert "(confirmed)" in lines[0] and "[[Ana Silva]]" in lines[0]
    assert meeting_gaps(plain, STEM) == []


def test_f003_actions_have_owner_and_date_or_are_unconfirmed(plain):
    """Every action in the accepted notes has an owner and a due date, or is explicitly marked *unconfirmed*."""
    _capture(plain)
    notes = "\n".join(CAP_LINES)
    discussion = "- [[Ana Silva]]: cut hurts (confirmed)"
    _w(
        plain,
        f"wiki/meetings/{STEM}.md",
        _page(
            discussion, "- [ ] Send plan\n- [ ] Call 👤 [[Rui]] 📅 2026-12-10", notes
        ),
    )
    assert any("Send plan" in g for g in meeting_gaps(plain, STEM))
    _w(
        plain,
        f"wiki/meetings/{STEM}.md",
        _page(
            discussion,
            "- [ ] Send plan #unconfirmed\n- [ ] Call 👤 [[Rui]] 📅 2026-12-10",
            notes,
        ),
    )
    assert meeting_gaps(plain, STEM) == []


def test_f003_pausing_the_clarify_loop_keeps_answers(fathom_env):  # noqa: F811
    """Pausing the clarify loop and resuming it later keeps the answers already given."""
    page = f"/vault/wiki/meetings/{STEM}.md"
    questions = ["Who said the cut is too deep?"]
    script(
        fathom_env,
        call("write_file", {"file_path": page, "content": "- cut (inferred)\n"}, "w1"),
        call("ask_user", {"questions": questions}, "a1"),
        call(
            "edit_file",
            {
                "file_path": page,
                "old_string": "(inferred)",
                "new_string": "(confirmed)",
            },
            "e1",
        ),
        AIMessage("Notes are complete."),
    )
    with FathomSession() as first:
        assert first.send("m1", "go").interrupt.payload["questions"] == questions
    # the first session is closed with the question pending; a new one resumes it
    with FathomSession() as second:
        assert second.pending("m1") is not None
        res = second.resume("m1", {"answers": ["Ana Silva"]})
    assert res.interrupt is None and res.reply == "Notes are complete."
    answers = [m.content for m in tool_messages(fathom_env.model)]
    assert any("Ana Silva" in a for a in answers)
    text = (fathom_env.vault / f"wiki/meetings/{STEM}.md").read_text(encoding="utf-8")
    assert "cut (confirmed)" in text


# Real notes from a capture and transcript: live check R4 (tests/live).



# ======================================================================
# F-006 Initiatives, platforms and dashboard
# ======================================================================


def test_f006_tagged_meeting_is_listed_on_initiative_and_platform_pages(plain):
    """After a meeting tagged with an initiative and a platform, both pages list the meeting, and the platform page lists its open actions.

    Proves the meeting and the open actions only; decisions are agent prose
    with no automatic check (F-006 criterion stays open).
    """
    _w(
        plain,
        "wiki/initiatives/atlas.md",
        "---\ntype: initiative\ntitle: Atlas\nstatus: green\nstatus_reason: ok\n"
        "status_date: 2026-12-01\nplatforms: ['[[Billing]]']\n---\n"
        "# Atlas\n\n## Status\n\nOk, see [[kickoff]].\n",
    )
    _w(
        plain,
        "wiki/platforms/billing.md",
        "---\ntype: platform\ntitle: Billing\nstatus: amber\nstatus_reason: ok\n"
        "status_date: 2026-12-01\n---\n# Billing\n\n## Status\n\nSee [[kickoff]].\n",
    )
    _w(
        plain,
        "wiki/meetings/kickoff.md",
        '---\ntype: meeting\ndate: 2026-12-04\ninitiatives: ["[[Atlas]]"]\n'
        'platforms: ["[[Billing]]"]\n---\n'
        "# Kickoff\n\n- [ ] Send plan 👤 [[Ana]] 📅 2026-12-10 "
        "#initiative/atlas #platform/billing ^a-aaaa\n",
    )
    refresh_derived(plain, {"wiki/meetings/kickoff.md"}, TODAY)
    atlas = (plain.root / "wiki/initiatives/atlas.md").read_text(encoding="utf-8")
    billing = (plain.root / "wiki/platforms/billing.md").read_text(encoding="utf-8")

    block = _block

    assert "[[kickoff]]" in block(atlas, "meetings")
    assert "[[kickoff]]" in block(billing, "meetings")
    assert "Send plan" in block(billing, "actions")
    scope = block(atlas, "scope")
    assert "| [[billing]] | not started | 0/1 |" in scope
    assert "- [ ] Send plan" in scope.split("### [[billing]]")[1]


def _block(text: str, name: str) -> str:
    return text.split(f"<!-- {name}:start -->")[1].split(f"<!-- {name}:end -->")[0]


def _portfolio_vault(vault: Vault) -> None:
    """Atlas touches Billing (one of two tasks done) and CRM (state set by hand)."""
    _w(
        vault,
        "wiki/initiatives/atlas.md",
        "---\ntype: initiative\ntitle: Atlas\nstatus: green\nstatus_reason: ok\n"
        "status_date: 2026-12-01\ngoal: Rollout\n"
        "platforms:\n"
        "  - platform: '[[Billing]]'\n    contacts: ['[[Ana Silva]]']\n"
        "    topics: ['Postgres 16 upgrade']\n"
        "  - platform: '[[CRM]]'\n    state: closed\n---\n"
        "# Atlas\n\n## Status\n\nOk, see [[kickoff]].\n\n## Objectives\n\nShip it.\n",
    )
    _w(
        vault,
        "wiki/platforms/billing.md",
        "---\ntype: platform\ntitle: Billing\nstatus: amber\nstatus_reason: ok\n"
        "status_date: 2026-12-01\ngoal: Bill\n"
        "team:\n  - person: '[[Ana Silva]]'\n    role: Product owner\n"
        "technologies: [Postgres]\nrepositories: ['https://git.example/billing']\n"
        "connects_to: ['[[CRM]]']\n---\n# Billing\n\n## Status\n\nSee [[kickoff]].\n",
    )
    _w(
        vault,
        "wiki/platforms/crm.md",
        "---\ntype: platform\ntitle: CRM\nstatus: green\nstatus_reason: ok\n"
        "status_date: 2026-12-01\ngoal: Sell\n---\n# CRM\n\n## Status\n\nSee [[kickoff]].\n",
    )
    _w(
        vault,
        "wiki/people/ana-silva.md",
        "---\ntype: person\ntitle: Ana Silva\n---\n# Ana Silva\n",
    )
    _w(
        vault,
        "wiki/meetings/kickoff.md",
        '---\ntype: meeting\ndate: 2026-12-04\ninitiatives: ["[[Atlas]]"]\n'
        'platforms: ["[[Billing]]"]\n---\n# Kickoff\n\n'
        "- [x] Draft plan 👤 [[Ana Silva]] 📅 2026-12-03 #initiative/atlas #platform/billing ^a-aaaa\n"
        "- [ ] Send plan 👤 [[Ana Silva]] 📅 2026-12-10 #initiative/atlas #platform/billing ^a-bbbb\n"
        "- [ ] Chase CRM 👤 [[Rui]] 📅 2026-12-11 #initiative/atlas #platform/crm ^a-cccc\n",
    )
    refresh_derived(vault, {"wiki/meetings/kickoff.md"}, TODAY)


def _read(vault: Vault, rel: str) -> str:
    return (vault.root / rel).read_text(encoding="utf-8")


def test_f006_platform_state_is_derived_with_an_override(plain):
    """The state of each platform in an initiative is derived from its tasks, and an explicit state overrides it."""
    _portfolio_vault(plain)
    scope = _block(_read(plain, "wiki/initiatives/atlas.md"), "scope")
    assert "| [[billing]] | in progress | 1/2 |" in scope
    # CRM has an open task, but the explicit state wins and is marked "(set)"
    assert "| [[crm]] | closed (set) | 0/1 |" in scope
    assert "- [ ] Chase CRM" in scope.split("### [[crm]]")[1]


def test_f006_done_tasks_stay_visible_in_the_scope(plain):
    """Done tasks stay visible in the initiative's scope, ticked, before the open ones."""
    _portfolio_vault(plain)
    scope = _block(_read(plain, "wiki/initiatives/atlas.md"), "scope")
    lines = scope.split("### [[billing]]")[1].split("###")[0]
    assert "- [x] Draft plan" in lines and "- [ ] Send plan" in lines
    assert lines.index("- [x] Draft plan") < lines.index("- [ ] Send plan")


def test_f006_platform_shows_profile_and_initiatives(plain):
    """A platform page shows its profile, and the initiatives touching the platform."""
    _portfolio_vault(plain)
    billing = _read(plain, "wiki/platforms/billing.md")
    profile = _block(billing, "profile")
    assert "[[ana-silva]]" in profile and "Product owner" in profile
    assert "Postgres" in profile and "https://git.example/billing" in profile
    assert "[[crm]]" in profile
    initiatives = _block(billing, "initiatives")
    assert "[[atlas]]" in initiatives and "in progress" in initiatives
    assert "Connected from" in _block(_read(plain, "wiki/platforms/crm.md"), "profile")


def test_f006_people_involvement(plain):
    """A person's page lists the platforms and initiatives they are involved in, and a person with none gets no section."""
    _portfolio_vault(plain)
    _w(plain, "wiki/people/zed.md", "---\ntype: person\ntitle: Zed\n---\n# Zed\n")
    refresh_derived(plain, {"wiki/people/zed.md"}, TODAY)
    ana = _read(plain, "wiki/people/ana-silva.md")
    block = _block(ana, "involvement")
    assert "## Involved in" in ana
    assert "[[billing]]" in block and "Product owner" in block
    assert "[[atlas]]" in block
    assert "Involved in" not in _read(plain, "wiki/people/zed.md")


def test_f006_two_portfolio_tables(plain):
    """`wiki/overview.md` has one table for initiatives and one for platforms."""
    _portfolio_vault(plain)
    overview = _read(plain, "wiki/overview.md")
    assert "## Initiatives" in overview and "## Platforms" in overview
    assert "[[atlas]]" in _block(overview, "portfolio-initiatives")
    platforms = _block(overview, "portfolio-platforms")
    assert "[[billing]]" in platforms and "[[crm]]" in platforms
    assert "<!-- portfolio:start -->" not in overview


def test_f006_dashboard_data_covers_initiatives_platforms_and_people(plain):
    """`dashboard_data` returns the initiatives, platforms and people, each with its page path."""
    _portfolio_vault(plain)
    data = dashboard_data(plain, TODAY)
    assert set(data) == {"initiatives", "platforms", "communities", "people"}
    (atlas,) = data["initiatives"]
    assert atlas["path"] == "wiki/initiatives/atlas.md"
    assert {r["platform"] for r in atlas["scope"]} == {"billing", "crm"}
    assert {p["path"] for p in data["platforms"]} == {
        "wiki/platforms/billing.md",
        "wiki/platforms/crm.md",
    }
    ana = next(p for p in data["people"] if p["path"] == "wiki/people/ana-silva.md")
    assert ana["platforms"][0]["role"] == "Product owner"


def test_f006_status_without_a_citation_is_flagged(plain):
    """Every status change on an initiative or platform page cites at least one source."""
    for rel, kind in (
        ("wiki/initiatives/atlas.md", "initiative"),
        ("wiki/platforms/billing.md", "platform"),
    ):
        _w(
            plain,
            rel,
            f"---\ntype: {kind}\nstatus: red\nstatus_reason: late\n"
            "status_date: 2026-12-01\n---\n# X\n\n## Status\n\nLate.\n",
        )
    warnings = refresh_derived(
        plain, {"wiki/initiatives/atlas.md", "wiki/platforms/billing.md"}, TODAY
    )
    assert "[[atlas]]: status has no cited source" in warnings
    assert "[[billing]]: status has no cited source" in warnings


# ======================================================================
# F-009 Network graph
# ======================================================================


def test_f009_a_link_from_a_to_b_is_an_edge_in_graph_json(plain):
    """A link from A to B produces an edge in `graph.json`."""
    _w(plain, "wiki/a.md", "---\ntype: page\n---\nSee [[B]].\n")
    _w(plain, "wiki/b.md", "---\ntype: page\n---\nb\n")
    write_graph(plain, build_graph(plain))
    data = (plain.root / "graph/graph.json").read_text(encoding="utf-8")
    assert {"source": "a", "target": "b", "kind": "links"} in json.loads(data)["edges"]


def test_f009_initiative_diagram_leaves_other_content_untouched(plain):
    """Initiative and platform diagrams are regenerated without touching any content outside the generated block."""
    head = "---\ntype: initiative\ntitle: Atlas\n---\n# Atlas\n\nMy intro.\n\n"
    tail = "\n\nOwner notes after.\n"
    _w(
        plain,
        "wiki/initiatives/atlas.md",
        f"{head}<!-- graph:start -->\nOLD\n<!-- graph:end -->{tail}",
    )
    _w(
        plain,
        "wiki/kickoff.md",
        "---\ntype: meeting\ninitiatives: ['[[Atlas]]']\n---\n",
    )
    update_status_diagrams(plain, build_graph(plain))
    text = (plain.root / "wiki/initiatives/atlas.md").read_text(encoding="utf-8")
    assert text.startswith(head) and text.endswith(f"<!-- graph:end -->{tail}")
    assert "OLD" not in text and "mermaid" in text


def test_f009_team_scope_technology_and_repository_edges(plain):
    """A platform's team, an initiative's scope and contacts, and a platform's technologies and repositories become typed edges."""
    _portfolio_vault(plain)
    g = build_graph(plain)
    kinds = {(u, v, d.get("kind")) for u, v, d in g.edges(data=True)}
    assert ("billing", "ana-silva", "team") in kinds
    assert ("atlas", "billing", "scope") in kinds
    assert ("atlas", "ana-silva", "contact") in kinds
    assert ("billing", "tech:postgres", "uses") in kinds
    assert ("billing", "repo:https://git.example/billing", "repo") in kinds
