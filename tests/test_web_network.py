"""The web UI's Graph and People screens (F-009, F-005). Offline."""

# ruff: noqa: F811
from __future__ import annotations

import networkx as nx
import pytest
from fastapi.testclient import TestClient
from test_mcp_agents import fathom_env as base_env  # noqa: F401
from test_web_work import AUTH, TOKEN, seed

from fathom.core.secrets import set_secret
from fathom.web.app import create_app
from fathom.web.network_api import graph_payload


@pytest.fixture
def env(base_env):
    return base_env


@pytest.fixture
def client(env):
    with TestClient(create_app(env.home, TOKEN)) as c:
        c.headers.update(AUTH)
        yield c


def seed_network(env) -> None:
    seed(
        env,
        "wiki/people/ana-silva.md",
        "---\ntype: person\ntitle: Ana Silva\nrole: Tech lead\norg: '[[acme]]'\n"
        "email: ana@example.org\naliases: [Ana]\nworks_with: ['[[Rui Costa]]']\n"
        "tags: [data]\n---\n# Ana Silva\n",
    )
    seed(
        env,
        "wiki/people/rui-costa.md",
        "---\ntype: person\ntitle: Rui Costa\n---\n# Rui Costa\n",
    )
    seed(env, "wiki/orgs/acme.md", "---\ntype: org\ntitle: Acme\n---\n# Acme\n")
    seed(
        env,
        "wiki/platforms/tidepool.md",
        "---\ntype: platform\ntitle: Tidepool\nstatus: green\n"
        "team:\n  - person: '[[Ana Silva]]'\n    role: Owner\n"
        "technologies: [Kafka]\n---\n# Tidepool\n",
    )
    seed(
        env,
        "wiki/meetings/2026-12-01-sync.md",
        "---\ntype: meeting\ntitle: Weekly sync\ndate: 2026-12-01\n"
        "attendees: ['[[Ana Silva]]', '[[Rui Costa]]']\n---\n# Sync\n\n"
        "- [ ] Send the budget 👤 [[Ana Silva]] 📅 2026-12-20 #platform/tidepool ^a-aaaa\n"
        "- [x] Old thing 👤 [[Ana Silva]] ^a-bbbb\n",
    )
    seed(env, "wiki/concepts/lonely.md", "---\ntype: concept\n---\n# Lonely\n")
    seed(env, "wiki/concepts/notes.md", "# Notes\n\nAna said [[Ana Silva]] likes it.\n")


def test_graph_all(env, client):
    seed_network(env)
    r = client.get("/api/graph")
    assert r.status_code == 200, r.text
    d = r.json()
    ids = {n["id"] for n in d["nodes"]}
    assert {"ana-silva", "tidepool", "tech:kafka", "2026-12-01-sync"} <= ids
    assert d["types"]["person"] == 2
    assert d["focus"] is None and d["truncated"] == 0
    team = [e for e in d["edges"] if e["kind"] == "team"]
    assert team == [
        {"source": "tidepool", "target": "ana-silva", "kind": "team", "role": "Owner"}
    ]
    ana = next(n for n in d["nodes"] if n["id"] == "ana-silva")
    assert ana["path"] == "wiki/people/ana-silva.md" and ana["degree"] >= 4


def test_graph_focus_depth_and_errors(env, client):
    seed_network(env)
    d = client.get("/api/graph", params={"focus": "Tidepool"}).json()
    assert d["focus"] == "tidepool"
    ids = {n["id"] for n in d["nodes"]}
    assert ids == {"tidepool", "ana-silva", "tech:kafka"}
    assert {n["id"]: n["distance"] for n in d["nodes"]}["tidepool"] == 0
    deeper = client.get("/api/graph", params={"focus": "tidepool", "depth": 2}).json()
    assert "rui-costa" in {n["id"] for n in deeper["nodes"]}
    typed = client.get(
        "/api/graph", params={"focus": "tidepool", "depth": 2, "types": "person"}
    ).json()
    assert {n["type"] for n in typed["nodes"]} == {"person", "platform"}  # focus kept
    assert client.get("/api/graph", params={"focus": "nope"}).status_code == 404
    assert client.get("/api/graph", params={"depth": 9}).status_code == 400


def test_graph_payload_keeps_best_connected():
    g = nx.MultiDiGraph()
    g.add_node("hub", type="page", title="Hub")
    for i in range(5):
        g.add_node(f"n{i}", type="page", title=f"N{i}")
        g.add_edge("hub", f"n{i}", kind="links")
    g.add_edge("n0", "n1", kind="links")
    d = graph_payload(g, limit=3)
    assert d["truncated"] == 3
    assert {n["id"] for n in d["nodes"]} == {"hub", "n0", "n1"}
    assert all(e["source"] in {"hub", "n0", "n1"} for e in d["edges"])


def test_people_list(env, client):
    seed_network(env)
    r = client.get("/api/people")
    assert r.status_code == 200, r.text
    people = {p["stem"]: p for p in r.json()["people"]}
    ana = people["ana-silva"]
    assert ana["title"] == "Ana Silva" and ana["role"] == "Tech lead"
    assert ana["org"]["title"] == "Acme" and ana["org"]["path"] == "wiki/orgs/acme.md"
    assert ana["emails"] == ["ana@example.org"] and ana["aliases"] == ["Ana"]
    assert ana["platforms"][0]["stem"] == "tidepool"
    assert ana["platforms"][0]["role"] == "Owner"
    assert (ana["open_task_count"], ana["meeting_count"]) == (1, 1)
    assert ana["id"] == "ana-silva"
    assert people["rui-costa"]["org"] is None


def test_person_detail(env, client):
    seed_network(env)
    r = client.get("/api/people/ana-silva")
    assert r.status_code == 200, r.text
    d = r.json()
    assert [m["title"] for m in d["meetings"]] == ["Weekly sync"]
    assert d["meetings"][0]["date"] == "2026-12-01"
    assert [t["id"] for t in d["tasks"]] == ["aaaa"]  # the done one is left out
    assert d["tasks"][0]["due"] == "2026-12-20"
    related = {(x["id"], x["kind"]) for x in d["related"]}
    assert ("rui-costa", "works_with") in related and ("acme", "org") in related
    # A page that links to her, not already listed as a meeting or a colleague.
    assert [x["id"] for x in d["mentioned_in"]] == ["notes"]
    assert client.get("/api/people/nobody").status_code == 404


def test_people_empty_vault(client):
    assert client.get("/api/people").json() == {"people": []}
    assert client.get("/api/graph").json()["edges"] == []


def test_secrets_masked(env, client):
    set_secret(env.home, "SOME_TOKEN", "sk-secret-value-123456")
    seed(
        env,
        "wiki/people/eve.md",
        "---\ntype: person\ntitle: Eve\nrole: sk-secret-value-123456\n---\n# Eve\n",
    )
    body = client.get("/api/people").text + client.get("/api/people/eve").text
    assert "sk-secret-value-123456" not in body


def test_review_fixes(env, client):
    seed_network(env)
    # Rui reports to Ana: on Ana's page he is a direct report, not her manager.
    seed(
        env,
        "wiki/people/rui-costa.md",
        "---\ntype: person\ntitle: Rui Costa\nreports_to: '[[Ana Silva]]'\n"
        "org: ['[[Acme Corp]]']\n---\n# Rui\n",
    )
    seed(env, "wiki/orgs/acme-corp.md", "---\ntype: org\ntitle: Acme Corp\n---\n# A\n")
    d = client.get("/api/people/ana-silva").json()
    assert ("rui-costa", "direct_report") in {
        (x["id"], x["kind"]) for x in d["related"]
    }
    rui = client.get("/api/people/rui-costa").json()
    assert ("ana-silva", "reports_to") in {(x["id"], x["kind"]) for x in rui["related"]}
    # An org linked by title in a list still resolves to its page.
    assert rui["org"]["path"] == "wiki/orgs/acme-corp.md"
    # Focus by title as well as by id; "index" lists every node for find.
    g = client.get("/api/graph", params={"focus": "Ana Silva"}).json()
    assert g["focus"] == "ana-silva"
    assert "tech:kafka" in {n["id"] for n in g["index"]}
    assert "tech:kafka" not in {n["id"] for n in g["nodes"]}


def test_person_named_like_another_page(env, client):
    # build_graph keeps one node per name; wiki/orgs/ sorts before wiki/people/.
    seed(env, "wiki/orgs/acme.md", "---\ntype: org\ntitle: Acme\n---\n# Acme\n")
    seed(env, "wiki/people/acme.md", "---\ntype: person\ntitle: Acme Person\n---\n")
    seed(
        env, "wiki/meetings/m.md", "---\ntype: meeting\nattendees: ['[[acme]]']\n---\n"
    )
    p = next(
        x for x in client.get("/api/people").json()["people"] if x["stem"] == "acme"
    )
    assert (p["id"], p["meeting_count"], p["links"]) == (None, 0, 0)
    d = client.get("/api/people/acme").json()
    assert d["id"] is None and d["meetings"] == [] and d["related"] == []


def test_hidden_pages_left_out_of_graph(env, client):
    seed_network(env)
    seed(env, "wiki/.trash/old-plan.md", "# Old\n\n[[Ana Silva]]\n")
    ids = {n["id"] for n in client.get("/api/graph").json()["index"]}
    assert "old-plan" not in ids and "ana-silva" in ids
