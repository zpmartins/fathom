from __future__ import annotations

import json

import pytest

from fathom.core.graph import (
    build_graph,
    neighbors,
    status_mermaid,
    update_status_diagrams,
    write_graph,
)
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault


def _w(vault: Vault, rel: str, text: str) -> None:
    p = vault.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "vault")
    v.root.mkdir()
    return v


def _graph_json(vault):
    return json.loads((vault.root / "graph" / "graph.json").read_text("utf-8"))


def test_link_a_to_b_produces_edge_in_graph_json(vault):
    _w(vault, "wiki/a.md", "---\ntype: page\n---\nSee [[B]].\n")
    _w(vault, "wiki/b.md", "---\ntype: page\n---\nb\n")
    write_graph(vault, build_graph(vault))
    data = _graph_json(vault)
    assert {"source": "a", "target": "b", "kind": "links"} in data["edges"]
    assert {"id": "a", "type": "page", "title": "a", "path": "wiki/a.md"} in data[
        "nodes"
    ]
    raw = (vault.root / "graph" / "graph.json").read_text("utf-8")
    assert raw.endswith("\n") and raw.startswith('{\n  "nodes"')


def test_frontmatter_relations_are_typed_edges(vault):
    _w(
        vault,
        "wiki/ana.md",
        "---\ntype: person\ntitle: Ana\nworks_with: ['[[João Costa]]']\n---\nx\n",
    )
    _w(vault, "wiki/joao-costa.md", "---\ntype: person\ntitle: João Costa\n---\nx\n")
    g = build_graph(vault)
    assert g.has_edge("ana", "joao-costa")
    kinds = {d["kind"] for _, _, d in g.edges(data=True)}
    assert kinds == {"works_with"}


def test_raw_links_become_raw_nodes_and_unresolved_skipped(vault):
    _w(vault, "wiki/a.md", "[[2026-01-01-note]] [[ghost]]\n")
    _w(vault, "raw/email/2026-01-01-note.md", "n\n")
    g = build_graph(vault)
    assert g.nodes["2026-01-01-note"]["type"] == "raw"
    assert "ghost" not in g


def test_wiki_wins_over_raw_stem(vault):
    _w(vault, "wiki/a.md", "[[dup]]\n")
    _w(vault, "wiki/dup.md", "---\ntype: page\n---\n")
    _w(vault, "raw/x/dup.md", "r\n")
    g = build_graph(vault)
    assert g.nodes["dup"]["type"] == "page"


def test_index_and_log_edges_skipped(vault):
    _w(vault, "wiki/index.md", "[[a]]\n")
    _w(vault, "wiki/log.md", "[[a]]\n")
    _w(vault, "wiki/a.md", "x\n")
    g = build_graph(vault)
    assert g.number_of_edges() == 0


def test_network_html_is_standalone(vault):
    _w(vault, "wiki/a.md", "[[b]]\n")
    _w(vault, "wiki/b.md", "---\ntype: initiative\ntitle: B\n---\n")
    paths = write_graph(vault, build_graph(vault))
    assert {p.name for p in paths} == {"graph.json", "network.html"}
    html = (vault.root / "graph" / "network.html").read_text("utf-8")
    assert 'src="http' not in html and 'href="http' not in html
    assert "http://" not in html and "https://" not in html
    assert "<select" in html and '"source": "a"' in html
    assert write_graph(vault, build_graph(vault)) == []


def test_html_escapes_script_end_in_titles(vault):
    _w(vault, "wiki/a.md", "---\ntitle: '</script><b>'\n---\n")
    write_graph(vault, build_graph(vault))
    html = (vault.root / "graph" / "network.html").read_text("utf-8")
    assert html.count("</script>") == 1


PROJECT = (
    "---\ntype: initiative\ntitle: Atlas\n---\n# Atlas\n\nHand written intro.\n\n"
    "## Network diagram\n\n<!-- graph:start -->\nOLD\n<!-- graph:end -->\n\n"
    "Owner notes after.\n"
)


def test_project_diagram_touches_only_generated_block(vault):
    _w(vault, "wiki/initiatives/atlas.md", PROJECT)
    _w(
        vault,
        "wiki/kickoff.md",
        "---\ntype: meeting\ninitiatives: ['[[Atlas]]']\n---\n",
    )
    page = vault.root / "wiki/initiatives/atlas.md"
    before_head, _ = PROJECT.split("<!-- graph:start -->")
    _, after_tail = PROJECT.split("<!-- graph:end -->")
    g = build_graph(vault)
    assert update_status_diagrams(vault, g) == [page]
    text = page.read_text("utf-8")
    assert text.startswith(before_head) and text.endswith(after_tail)
    assert "```mermaid" in text and "OLD" not in text
    assert update_status_diagrams(vault, build_graph(vault)) == []
    assert page.read_text("utf-8") == text


def test_project_diagram_appends_block_when_missing(vault):
    _w(vault, "wiki/initiatives/atlas.md", "---\ntype: initiative\n---\n# Atlas\n")
    update_status_diagrams(vault, build_graph(vault))
    text = (vault.root / "wiki/initiatives/atlas.md").read_text("utf-8")
    assert "## Network diagram" in text and "<!-- graph:start -->" in text


def test_malformed_project_markers_skipped(vault):
    bad = "# Atlas\n<!-- graph:start -->\nx\n<!-- graph:start -->\n<!-- graph:end -->\n"
    _w(vault, "wiki/initiatives/atlas.md", bad)
    _w(vault, "wiki/initiatives/beta.md", "# Beta\n")
    changed = update_status_diagrams(vault, build_graph(vault))
    assert [p.name for p in changed] == ["beta.md"]
    assert (vault.root / "wiki/initiatives/atlas.md").read_text("utf-8") == bad


def test_mermaid_escapes_quotes_and_accents(vault):
    _w(vault, "wiki/initiatives/atlas.md", "---\ntype: initiative\ntitle: Atlas\n---\n")
    _w(
        vault,
        "wiki/ana.md",
        '---\ntype: person\ntitle: Ana "AS" Sá\ninitiatives: ["[[Atlas]]"]\n---\n[[atlas]]\n',
    )
    out = status_mermaid(build_graph(vault), "atlas")
    assert out.startswith("```mermaid\ngraph LR")
    assert "Ana #quot;AS#quot; Sá" in out
    assert out.rstrip().endswith("```")
    lines = out.splitlines()
    assert any(ln.strip().startswith("n0") for ln in lines)
    assert any("-->|initiatives|" in ln for ln in lines)
    assert any("-->" in ln and "|" not in ln for ln in lines)  # plain links edge
    for ln in lines[2:-1]:
        assert ln.count('"') % 2 == 0


def _chain(vault):
    _w(vault, "wiki/a.md", "[[b]]\n")
    _w(vault, "wiki/b.md", "[[c]]\n")
    _w(vault, "wiki/c.md", "[[d]]\n")
    _w(vault, "wiki/d.md", "[[e]]\n")
    _w(vault, "wiki/e.md", "x\n")


def test_graph_neighbors_depth_capped(vault):
    _chain(vault)
    t = make_core_tools(vault)["graph_neighbors"]
    d1 = t.invoke({"node": "a"})
    assert d1 == "- [[b]] (page) via links"
    d9 = t.invoke({"node": "[[a]]", "depth": 9})
    assert "[[d]]" in d9 and "[[e]]" not in d9
    assert t.invoke({"node": "nope"}).startswith("No such node")


def test_project_diagram_goes_under_existing_heading(vault):
    _w(
        vault,
        "wiki/initiatives/atlas.md",
        "# Atlas\n\n## Network diagram\n\n## Other\n",
    )
    update_status_diagrams(vault, build_graph(vault))
    text = (vault.root / "wiki/initiatives/atlas.md").read_text("utf-8")
    assert text.count("## Network diagram") == 1
    assert text.startswith("# Atlas\n\n## Network diagram\n\n<!-- graph:start -->\n")
    assert text.endswith("<!-- graph:end -->\n\n## Other\n")


def _plat(vault, stem, extra=""):
    _w(
        vault,
        f"wiki/platforms/{stem}.md",
        f"---\ntype: platform\ntitle: {stem.title()}\n{extra}---\n",
    )


def _person(vault, stem, title):
    _w(vault, f"wiki/{stem}.md", f"---\ntype: person\ntitle: {title}\n---\n")


def test_team_edge_with_role(vault):
    _person(vault, "ana-silva", "Ana Silva")
    _person(vault, "rui", "Rui")
    _plat(
        vault,
        "billing",
        'team:\n  - {person: "[[Ana Silva]]", role: Product owner}\n  - "[[Rui]]"\n',
    )
    g = build_graph(vault)
    (d,) = g.get_edge_data("billing", "ana-silva").values()
    assert d == {"kind": "team", "role": "Product owner"}
    (d,) = g.get_edge_data("billing", "rui").values()
    assert d == {"kind": "team", "role": ""}


def test_team_duplicate_keeps_first_role(vault):
    _person(vault, "ana", "Ana")
    _plat(
        vault,
        "billing",
        "team:\n  - {person: '[[Ana]]', role: A}\n  - {person: '[[Ana]]', role: B}\n",
    )
    (d,) = build_graph(vault).get_edge_data("billing", "ana").values()
    assert d["role"] == "A"


def test_scope_and_contact_edges(vault):
    _plat(vault, "billing")
    _person(vault, "rui", "Rui")
    _w(
        vault,
        "wiki/initiatives/mig.md",
        "---\ntype: initiative\nplatforms:\n  - platform: '[[Billing]]'\n    contacts: ['[[Rui]]']\n  - '[[Billing]]'\n---\n",
    )
    g = build_graph(vault)
    assert [d["kind"] for d in g.get_edge_data("mig", "billing").values()] == ["scope"]
    assert [d["kind"] for d in g.get_edge_data("mig", "rui").values()] == ["contact"]


def test_platforms_field_generic_on_other_types(vault):
    _plat(vault, "billing")
    _w(vault, "wiki/m.md", "---\ntype: meeting\nplatforms: ['[[Billing]]']\n---\n")
    assert [
        d["kind"] for d in build_graph(vault).get_edge_data("m", "billing").values()
    ] == ["platforms"]


def test_technology_virtual_node_and_page_preference(vault):
    _plat(vault, "billing", "technologies: [Postgres]\n")
    g = build_graph(vault)
    assert g.nodes["tech:postgres"] == {"type": "technology", "title": "Postgres"}
    assert g.has_edge("billing", "tech:postgres")
    write_graph(vault, g)
    _w(vault, "wiki/concepts/postgres.md", "---\ntype: concept\ntitle: Postgres\n---\n")
    g = build_graph(vault)
    assert "tech:postgres" not in g
    assert g.has_edge("billing", "postgres")


def test_which_platforms_use_postgres(vault):
    _plat(vault, "billing", "technologies: [Postgres]\n")
    _plat(vault, "crm", "technologies: [postgres, Kafka]\n")
    _plat(vault, "web", "technologies: [React]\n")
    g = build_graph(vault)
    assert sorted(g.predecessors("tech:postgres")) == ["billing", "crm"]


def test_repo_nodes_excluded_from_diagram(vault):
    _plat(vault, "billing", "repositories: ['org/billing-api']\n")
    g = build_graph(vault)
    assert g.nodes["repo:org/billing-api"] == {
        "type": "repository",
        "title": "org/billing-api",
    }
    assert g.has_edge("billing", "repo:org/billing-api")
    write_graph(vault, g)
    assert "billing-api" not in status_mermaid(g, "billing")


def test_diagram_limit_adds_more_node(vault):
    team = "".join(f"  - '[[P{i:02d}]]'\n" for i in range(30))
    for i in range(30):
        _person(vault, f"p{i:02d}", f"P{i:02d}")
    _plat(vault, "billing", "team:\n" + team)
    out = status_mermaid(build_graph(vault), "billing")
    assert out.count('["') == 26 and '"+6 more"' in out
    assert '["Billing"]' in out
    assert "P23" in out and "P24" not in out
    assert out.count("-->") == 24


def test_neighbors_shows_team_role(vault):
    _person(vault, "ana", "Ana")
    _plat(
        vault,
        "billing",
        "team:\n  - {person: '[[Ana]]', role: Product owner}\n  - {person: '[[Ghost]]', role: x}\n",
    )
    _plat(vault, "crm", "technologies: [Kafka]\n")
    t = make_core_tools(vault)["graph_neighbors"]
    assert (
        t.invoke({"node": "billing"}) == "- [[ana]] (person) via team (Product owner)"
    )
    assert t.invoke({"node": "crm"}) == "- tech:kafka (technology) via uses"


def test_neighbors_team_role_wins_over_links(vault):
    _person(vault, "ana", "Ana")
    _w(
        vault,
        "wiki/platforms/billing.md",
        "---\ntype: platform\ntitle: Billing\nteam:\n  - {person: '[[Ana]]', role: Product owner}\n---\nSee [[Ana]].\n",
    )
    t = make_core_tools(vault)["graph_neighbors"]
    assert (
        t.invoke({"node": "billing"}) == "- [[ana]] (person) via team (Product owner)"
    )


def test_mermaid_team_role_label_and_pipe_escape(vault):
    _person(vault, "ana", "Ana")
    _person(vault, "rui", "Rui")
    _plat(
        vault,
        "billing",
        "team:\n  - {person: '[[Ana]]', role: Product owner}\n  - {person: '[[Rui]]', role: 'Dev | Ops'}\n",
    )
    out = status_mermaid(build_graph(vault), "billing")
    assert "-->|team: Product owner|" in out
    assert "-->|team: Dev / Ops|" in out


def test_graph_neighbors_accepts_repo_ref(vault):
    _plat(vault, "billing", "repositories: ['org/billing-api']\n")
    t = make_core_tools(vault)["graph_neighbors"]
    assert (
        t.invoke({"node": "repo:org/billing-api"})
        == "- [[billing]] (platform) via repo"
    )


def test_graph_neighbors_mixed_case_repo(vault):
    _plat(vault, "billing", "repositories: ['org/Billing-API']\n")
    g = build_graph(vault)
    assert g.nodes["repo:org/billing-api"]["title"] == "org/Billing-API"
    assert neighbors(g, "repo:org/Billing-API") == [("billing", "platform", "repo")]
    t = make_core_tools(vault)["graph_neighbors"]
    want = "- [[billing]] (platform) via repo"
    assert t.invoke({"node": "repo:org/Billing-API"}) == want
    assert t.invoke({"node": "Repo:org/Billing-API"}) == want


def test_links_inside_generated_blocks_are_not_edges(vault):
    _w(
        vault,
        "wiki/a.md",
        "See [[B]].\n<!-- scope:start -->\n[[C]]\n<!-- scope:end -->\n"
        "<!-- actions:start -->\n- [ ] x — [[c#^a-aaaa]]\n<!-- actions:end -->\n",
    )
    _w(vault, "wiki/b.md", "b\n")
    _w(vault, "wiki/c.md", "c\n")
    g = build_graph(vault)
    assert g.has_edge("a", "b")
    assert not g.has_edge("a", "c")
