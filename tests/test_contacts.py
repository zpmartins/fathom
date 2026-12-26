from __future__ import annotations

import pytest
import test_cli

from fathom.core import contacts as contacts_mod
from fathom.core.contacts import Candidate, duplicate_candidates
from fathom.core.registry import builtin_agents_dir, discover_agents
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault

env = test_cli.env
invoke = test_cli.invoke


def _w(vault: Vault, rel: str, text: str) -> None:
    p = vault.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))


def _person(vault, stem, title, extra=""):
    _w(
        vault,
        f"wiki/people/{stem}.md",
        f"---\ntype: person\ntitle: {title}\n{extra}---\n# {title}\n",
    )


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "vault")
    v.root.mkdir()
    return v


def test_initial_and_same_email_proposed(vault):
    _person(vault, "ana-silva", "Ana Silva", "email: ana@x.pt\n")
    _person(vault, "a-silva", "A. Silva", "email: [ANA@x.pt]\n")
    assert duplicate_candidates(vault) == [
        Candidate("a-silva", "ana-silva", ["same email", "similar name"], 2.0)
    ]


def test_accent_variants_match(vault):
    _person(vault, "joao-costa", "João Costa")
    _person(vault, "joao-costa-2", "Joao Costa")
    [c] = duplicate_candidates(vault)
    assert c.reasons == ["similar name"]


def test_aliases_compared(vault):
    _person(vault, "x", "Xavier Pereira", "aliases: [Ana Silva]\n")
    _person(vault, "ana", "Ana Silva")
    assert [c.reasons for c in duplicate_candidates(vault)] == [["similar name"]]


def test_different_people_not_proposed(vault):
    _person(vault, "ana-silva", "Ana Silva")
    _person(vault, "rui-silva", "Rui Silva")
    assert duplicate_candidates(vault) == []


def test_similar_content_from_indexer(vault):
    _person(vault, "p", "Maria Gomes")
    _person(vault, "q", "Zeca Tavares")

    class Idx:
        def near_duplicates(self, type, threshold=0.92):
            return [("q", "p", 0.95)]

    [c] = duplicate_candidates(vault, Idx())
    assert (c.a, c.b, c.reasons) == ("p", "q", ["similar content"])


def test_orgs_and_bad_type(vault):
    _w(vault, "wiki/orgs/acme.md", "---\ntype: org\ntitle: Acme\n---\n")
    _w(vault, "wiki/orgs/acme-sa.md", "---\ntype: org\ntitle: Acme\n---\n")
    assert len(duplicate_candidates(vault, type="org")) == 1
    with pytest.raises(ValueError):
        duplicate_candidates(vault, type="project")
    assert (
        make_core_tools(vault)["find_duplicates"]
        .invoke({"type": "x"})
        .startswith("Error:")
    )


def test_find_duplicates_never_writes(vault):
    _person(vault, "ana-silva", "Ana Silva", "email: a@x.pt\n")
    _person(vault, "a-silva", "A. Silva", "email: a@x.pt\n")

    def snap():
        return {
            p: p.read_bytes() for p in (vault.root / "wiki").rglob("*") if p.is_file()
        }

    before = snap()
    tool = make_core_tools(vault)["find_duplicates"]
    out = tool.invoke({})
    assert out == "- [[a-silva]] ↔ [[ana-silva]]: same email, similar name"
    assert snap() == before
    for p in (vault.root / "wiki/people").glob("*.md"):
        p.unlink()
    assert tool.invoke({}) == "No duplicate candidates."


def test_agent_registered():
    result = discover_agents([builtin_agents_dir()])
    spec = next(s for s in result.agents if s.name == "contacts")
    assert "contacts" in spec.tools
    assert contacts_mod


def test_cli_people_filter(env, monkeypatch):
    v = Vault(env.vault)
    _person(v, "ana-silva", "Ana Silva", "org: Acme\nrole: CFO\nemail: ana@x.pt\n")
    _person(v, "joao", "João Costa")
    r = invoke("people")
    assert "Ana Silva" in r.output and "João" in r.output and "CFO" in r.output
    r = invoke("people", "joao")
    assert r.exit_code == 0 and "João" in r.output and "Ana" not in r.output


def test_cli_people_merge(env, monkeypatch):
    sent = []
    monkeypatch.setattr(
        "fathom.cli.app._one_shot", lambda text, *a, **k: sent.append(text)
    )
    r = invoke("people", "merge", "ana", "a-silva")
    assert r.exit_code == 0, r.output
    assert sent == [
        "Merge the person page [[a-silva]] into [[ana]]. The owner approved this merge."
    ]
    r = invoke("people", "merge", "ana")
    assert r.exit_code == 1 and "usage" in r.output and len(sent) == 1
