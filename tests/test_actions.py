from __future__ import annotations

import difflib
from datetime import date

import pytest
import test_cli

from fathom.core.actions import (
    ACTION_RE,
    ActionItem,
    filter_actions,
    new_action_id,
    regenerate_actions,
    render_actions_md,
    scan_actions,
    set_action_done,
)
from fathom.core.registry import builtin_agents_dir, discover_agents
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault

env = test_cli.env
invoke = test_cli.invoke
FULL = (
    "- [ ] Send revised budget 👤 [[Ana Silva]] 📅 2026-12-12 #initiative/atlas ^a-7f3k"
)
TODAY = date(2026, 12, 4)


def _w(vault: Vault, rel: str, text: str) -> None:
    p = vault.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "vault")
    v.root.mkdir()
    return v


def _item(**kw) -> ActionItem:
    base = {
        "id": "aaaa",
        "text": "t",
        "done": False,
        "owner": "Ana",
        "due": date(2026, 12, 20),
        "bad_due": False,
        "initiatives": [],
        "platforms": [],
        "path": "wiki/x.md",
        "line_no": 1,
    }
    base.update(kw)
    return ActionItem(**base)


def test_parse_full_and_minimal_lines(vault):
    _w(vault, "wiki/m.md", f"# M\n\n{FULL}\n  - [X] Plain ^a-abcd  \n")
    items = scan_actions(vault)
    full, minimal = items
    assert (full.id, full.text, full.owner, full.due) == (
        "7f3k",
        "Send revised budget",
        "Ana Silva",
        date(2026, 12, 12),
    )
    assert full.initiatives == ["atlas"] and not full.done and full.line_no == 3
    assert full.path == "wiki/m.md"
    assert minimal.done and minimal.owner is None and minimal.due is None
    assert minimal.text == "Plain" and not minimal.bad_due
    assert ACTION_RE.match(FULL)


def test_bad_due_date(vault):
    _w(vault, "wiki/m.md", "- [ ] X 📅 2026-13-45 ^a-abcd\n")
    (it,) = scan_actions(vault)
    assert it.due is None and it.bad_due


def test_line_without_id_is_not_an_action(vault):
    _w(vault, "wiki/m.md", "- [ ] No id here\n- [ ] ^a-ab\n- [ ] x ^a-abcd trailing\n")
    assert scan_actions(vault) == []


def test_scan_skips_actions_md(vault):
    _w(vault, "wiki/actions.md", "- [ ] X ^a-abcd\n")
    assert scan_actions(vault) == []


def test_new_action_id():
    i = new_action_id({"aaaa"})
    assert len(i) == 4 and i.isalnum() and i == i.lower() and i != "aaaa"


def test_tick_changes_exactly_one_line(vault):
    text = f"# M\r\nintro\r\n{FULL}\r\n- [ ] Other ^a-zzzz\r\nlast no newline"
    _w(vault, "wiki/m.md", text)
    path = set_action_done(vault, "7f3k")
    new = path.read_bytes().decode("utf-8")
    diff = [
        d for d in difflib.ndiff(text.split("\r\n"), new.split("\r\n")) if d[0] in "+-"
    ]
    assert len(diff) == 2
    assert diff[0][2:].replace("[ ]", "[x]", 1) == diff[1][2:]
    assert new.count("\r\n") == text.count("\r\n")
    set_action_done(vault, "7f3k", False)
    assert path.read_bytes().decode("utf-8") == text


def test_unknown_id_keyerror(vault):
    _w(vault, "wiki/m.md", FULL + "\n")
    with pytest.raises(KeyError):
        set_action_done(vault, "nope")


def test_unowned_or_undated_in_needs_attention():
    out = render_actions_md(
        [
            _item(id="aaaa", owner=None, text="no owner"),
            _item(id="bbbb", due=None, text="no date"),
            _item(id="cccc", due=date(2026, 12, 1), text="late"),
            _item(id="dddd", bad_due=True, due=None, text="bad"),
            _item(id="eeee", done=True, owner=None, text="done"),
        ],
        TODAY,
    )
    attn = out.split("## Needs attention")[1].split("\n## ")[0]
    for r in ("[no owner]", "[no due date]", "[overdue]", "[bad date]"):
        assert r in attn
    assert "done" not in out.split("# Action items")[1]
    assert "type: action-list" in out and "updated: 2026-12-04" in out
    assert "[[x#^a-aaaa]]" in out


def test_render_groups_and_sorts():
    out = render_actions_md(
        [
            _item(id="bbbb", initiatives=["atlas"], due=date(2026, 12, 25), text="B"),
            _item(id="aaaa", initiatives=["atlas"], due=date(2026, 12, 21), text="A"),
            _item(id="cccc", initiatives=[], text="C"),
        ],
        TODAY,
    )
    assert out.index("### atlas") < out.index("## No initiative, platform or community")
    assert out.index("- [ ] A ") < out.index("- [ ] B ")
    assert "- [ ] A 👤 [[Ana]] 📅 2026-12-21 — [[x#^a-aaaa]]" in out


def test_regeneration_is_stable_and_hand_edit_detected(vault):
    _w(vault, "wiki/m.md", FULL + "\n")
    r = regenerate_actions(vault, TODAY)
    assert r.changed and not r.hand_edited and r.path.name == "actions.md"
    first = r.path.read_bytes()
    r2 = regenerate_actions(vault, date(2026, 12, 5))
    assert not r2.changed and not r2.hand_edited and r.path.read_bytes() == first
    text = r.path.read_text("utf-8").replace("Send revised", "Sent revised")
    r.path.write_text(text, encoding="utf-8")
    r3 = regenerate_actions(vault, TODAY)
    assert r3.hand_edited and r3.changed
    assert "Send revised" in r3.path.read_text("utf-8")
    assert not regenerate_actions(vault, TODAY).hand_edited


def test_missing_marker_is_hand_edited(vault):
    _w(vault, "wiki/m.md", FULL + "\n")
    _w(vault, "wiki/actions.md", "# mine\n")
    assert regenerate_actions(vault, TODAY).hand_edited


def test_actions_not_a_graph_hub(vault):
    from fathom.core.graph import build_graph

    _w(vault, "wiki/a.md", "x\n")
    _w(vault, "wiki/actions.md", "[[a]]\n")
    assert build_graph(vault).number_of_edges() == 0


def test_duplicate_ids_flagged_and_update_refuses(vault):
    _w(vault, "wiki/a.md", "- [ ] One 👤 [[A]] 📅 2026-12-30 ^a-dup1\n")
    _w(vault, "wiki/b.md", "- [ ] Two 👤 [[A]] 📅 2026-12-30 ^a-dup1\n")
    out = render_actions_md(scan_actions(vault), TODAY)
    assert out.count("[duplicate id]") == 2
    with pytest.raises(ValueError, match="a.*b"):
        set_action_done(vault, "dup1")
    assert "[ ]" in (vault.root / "wiki/a.md").read_text()


def test_tools(vault):
    _w(
        vault,
        "wiki/m.md",
        "- [ ] One 👤 [[Ana]] 📅 2026-12-10 #initiative/atlas ^a-aaaa\n"
        "- [ ] Two 👤 [[Bob]] 📅 2027-01-10 ^a-bbbb\n"
        "- [x] Three 👤 [[Ana]] ^a-cccc\n",
    )
    tools = make_core_tools(vault)
    la, ua = tools["list_actions"], tools["update_action"]
    out = la.invoke({})
    assert "One" in out and "Two" in out and "Three" not in out
    assert "Three" in la.invoke({"include_done": True})
    assert "Two" not in la.invoke({"initiative": "Atlas"})
    assert "Two" not in la.invoke({"owner": "ana"})
    assert "Two" not in la.invoke({"due_before": "2026-12-31"})
    assert la.invoke({"due_before": "soon"}).startswith("Error")
    assert "Error" in ua.invoke({"action_id": "zzzz", "done": True})
    assert "aaaa" in ua.invoke({"action_id": "aaaa", "done": True})
    assert "- [x] One" in (vault.root / "wiki/m.md").read_text()
    assert (vault.root / "wiki/actions.md").is_file()
    assert "One" not in la.invoke({})


def test_actions_agent_and_default_rules():
    r = discover_agents([builtin_agents_dir()])
    assert r.errors == []
    a = next(x for x in r.agents if x.name == "actions")
    assert a.tools == ["files", "search", "actions"]
    assert "## Questions" in a.prompt and "^a-" in a.prompt
    from fathom.core.registry import _CORE_TOOL_MAP

    assert _CORE_TOOL_MAP["actions"] == ("list_actions", "update_action")
    rules = (builtin_agents_dir().parent / "defaults/approvals.yaml").read_text()
    assert "list_actions" in rules and "update_action" in rules


def _seed(env, text):
    p = env.vault / "wiki/m.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    Vault(env.vault).commit("seed")


def test_cli_actions_done_commits(env):
    _seed(env, FULL + "\n")
    r = invoke("actions", "done", "7f3k")
    assert r.exit_code == 0, r.output
    assert "- [x] Send revised" in (env.vault / "wiki/m.md").read_text()
    assert (
        Vault(env.vault)._run("log", "--format=%s", "-1") == "fathom: action 7f3k done"
    )
    assert (env.vault / "wiki/actions.md").is_file()


def test_cli_actions_done_refreshes_status_blocks(env):
    from fathom.core.derived import refresh_derived

    v = Vault(env.vault)
    pages = {
        "wiki/initiatives/atlas.md": (
            "---\ntype: initiative\ntitle: Atlas\nplatforms: ['[[billing]]']\n---\n"
            "# Atlas\n\n## Scope\n"
        ),
        "wiki/platforms/billing.md": (
            "---\ntype: platform\ntitle: Billing\n---\n# Billing\n\n## Open actions\n"
        ),
        "wiki/m.md": FULL.replace(" ^a-", " #platform/billing ^a-") + "\n",
    }
    for rel, text in pages.items():
        _w(v, rel, text)
    refresh_derived(v, set(pages))
    v.commit("seed")
    head = v._run("rev-parse", "HEAD")
    atlas = env.vault / "wiki/initiatives/atlas.md"
    billing = env.vault / "wiki/platforms/billing.md"
    assert "- [ ] Send revised" in atlas.read_text()
    assert "Send revised" in billing.read_text()
    r = invoke("actions", "done", "7f3k")
    assert r.exit_code == 0, r.output
    assert "- [x] Send revised" in atlas.read_text()
    assert "Send revised" not in billing.read_text().split("## Open actions")[1]
    # one commit holds the tick and every refreshed block
    assert v._run("rev-list", "--count", f"{head}..HEAD") == "1"
    files = set(v._run("show", "--name-only", "--format=", "HEAD").split())
    assert {"wiki/m.md", "wiki/initiatives/atlas.md", "wiki/actions.md"} <= files
    assert not v.is_dirty()


def test_cli_actions_done_errors(env):
    _seed(env, "- [ ] A ^a-dup1\n- [ ] B ^a-dup1\n")
    r = invoke("actions", "done", "nope")
    assert r.exit_code == 1 and "nope" in r.output
    r = invoke("actions", "done", "dup1")
    assert r.exit_code == 1 and "m" in r.output and "dup1" in r.output


def test_cli_actions_lists_filters_and_warns(env):
    _seed(env, FULL + "\n- [ ] Other 👤 [[Bob]] ^a-bbbb\n")
    r = invoke("actions")
    assert r.exit_code == 0, r.output
    assert "Send revised" in r.output and "Other" in r.output
    r = invoke("actions", "--owner", "bob")
    assert "Other" in r.output and "Send revised" not in r.output
    r = invoke("actions", "--initiative", "atlas")
    assert "Send revised" in r.output and "Other" not in r.output
    r = invoke("actions", "--due-before", "2026-12-01")
    assert "Send revised" not in r.output
    invoke("actions", "done", "bbbb")
    (env.vault / "wiki/actions.md").write_text("hand\n", encoding="utf-8")
    r = invoke("actions")
    assert "hand-edited" in r.output


def test_filter_actions():
    items = [
        _item(id="aaaa", owner="João", initiatives=["Atlas"], due=date(2026, 12, 10)),
        _item(id="bbbb", owner="Ana", due=None),
        _item(id="cccc", owner="Ana", done=True, due=date(2026, 12, 1)),
    ]
    ids = lambda **kw: [i.id for i in filter_actions(items, **kw)]
    assert ids() == ["aaaa", "bbbb"]
    assert ids(include_done=True) == ["aaaa", "bbbb", "cccc"]
    assert ids(initiative="atlas") == ["aaaa"]
    assert ids(owner="joao") == ["aaaa"]
    assert ids(owner="JOÃO") == ["aaaa"]
    assert ids(cutoff=date(2026, 12, 31)) == ["aaaa"]
    assert ids(cutoff=date(2026, 12, 31), include_done=True) == ["aaaa", "cccc"]
    assert ids(cutoff=date(2026, 12, 10)) == []


def test_parse_both_tags():
    from fathom.core.actions import parse_line

    it = parse_line(
        "- [ ] Move DB 👤 [[Ana]] #initiative/cloud-migration #platform/billing ^a-ab12"
    )
    assert it.initiatives == ["cloud-migration"] and it.platforms == ["billing"]


def test_project_tag_no_longer_recognised():
    from fathom.core.actions import parse_line

    it = parse_line("- [ ] X #project/atlas ^a-ab12")
    assert it.initiatives == [] and it.platforms == []


def test_filter_by_initiative_and_platform():
    items = [
        _item(id="aaaa", initiatives=["cloud-migration"], platforms=["billing"]),
        _item(id="bbbb", initiatives=["cloud-migration"], platforms=["crm"]),
        _item(id="cccc", platforms=["billing"]),
    ]
    got = filter_actions(items, initiative="Cloud-Migration", platform="billing")
    assert [i.id for i in got] == ["aaaa"]


def test_actions_md_grouping():
    out = render_actions_md(
        [
            _item(id="aaaa", initiatives=["cm"], platforms=["billing"], text="Both"),
            _item(id="bbbb", initiatives=["cm"], text="Init"),
            _item(id="cccc", platforms=["crm"], text="Plat"),
            _item(id="dddd", text="Loose"),
            _item(id="eeee", communities=["arch-guild"], text="Guild"),
            _item(id="ffff", platforms=["crm"], communities=["arch-guild"], text="PG"),
        ],
        TODAY,
    )
    a = out.index("## By initiative")
    b = out.index("## By platform")
    g = out.index("## By community")
    c = out.index("## No initiative, platform or community")
    assert a < b < g < c
    assert "### cm" in out[a:b] and "Both" in out[a:b]
    assert "### crm" in out[b:g] and "Both" not in out[b:g] and "PG" in out[b:g]
    # a community's to-do shows under it only when no initiative or platform has it
    assert "### arch-guild" in out[g:c] and "Guild" in out[g:c] and "PG" not in out[g:c]
    assert "### billing" not in out
    assert "Loose" in out[c:] and "Guild" not in out[c:]


def test_community_tag_is_parsed_and_filtered():
    from fathom.core.actions import parse_line

    it = parse_line("- [ ] Draft the ADR #community/arch-guild #platform/crm ^a-ab12")
    assert it.communities == ["arch-guild"] and it.platforms == ["crm"]
    other = parse_line("- [ ] Other ^a-cd34")
    assert filter_actions([it, other], community="Arch-Guild") == [it]


def test_list_actions_tool_platform_filter(vault):
    _w(
        vault,
        "wiki/m.md",
        "- [ ] One #platform/billing ^a-aaaa\n- [ ] Two #platform/crm ^a-bbbb\n",
    )
    out = make_core_tools(vault)["list_actions"].invoke({"platform": "Billing"})
    assert "One" in out and "Two" not in out


def test_cli_actions_initiative_flag(env):
    _seed(env, FULL + "\n- [ ] Other 👤 [[Bob]] #platform/crm ^a-bbbb\n")
    r = invoke("actions", "--initiative", "atlas")
    assert "Send revised" in r.output and "Other" not in r.output
    r = invoke("actions", "--platform", "crm")
    assert "Other" in r.output and "Send revised" not in r.output
