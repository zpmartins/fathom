"""Themes from the graph of the wiki (F-030). Offline, no model."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import themes
from fathom.core.config import load_config
from fathom.core.health import link_report
from fathom.core.vault import Vault
from fathom.web.app import create_app

runner = CliRunner()
TOKEN = "test-token-123456"


def page(kind: str, title: str, links: list[str], extra: str = "") -> str:
    body = " ".join(f"[[{x}]]" for x in links)
    return f"---\ntype: {kind}\ntitle: {title}\n{extra}---\n# {title}\n\n{body}\n"


# Two clusters: billing (platform, initiative, people, a meeting) and data
# (platform, concept, people), with one link between them.
PAGES = {
    "wiki/platforms/billing.md": page(
        "platform", "Billing", ["ana", "rui", "move-to-stripe"]
    ),
    "wiki/initiatives/move-to-stripe.md": page(
        "initiative", "Move to Stripe", ["billing", "ana", "rui"]
    ),
    "wiki/people/ana.md": page("person", "Ana", ["billing", "move-to-stripe", "rui"]),
    "wiki/people/rui.md": page("person", "Rui", ["billing", "ana"]),
    "wiki/meetings/2026-12-01-billing.md": page(
        "meeting",
        "Billing sync",
        ["billing", "ana", "rui", "move-to-stripe"],
        "date: 2026-12-01\n",
    )
    + "\n- [ ] Ask Stripe for a quote ^a-bq01\n",
    "wiki/platforms/lake.md": page("platform", "Lake", ["eva", "joao", "contracts"]),
    "wiki/concepts/contracts.md": page(
        "concept", "Data contracts", ["lake", "eva", "joao"]
    ),
    "wiki/people/eva.md": page(
        "person", "Eva", ["lake", "contracts", "joao", "billing"]
    ),
    "wiki/people/joao.md": page("person", "Joao", ["lake", "eva", "contracts"]),
}
INDEX = "# Index\n\n## Platforms\n\n- [[billing]]\n- [[lake]]\n"


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    vault_dir = tmp_path / "vault"
    (home / "config.yaml").write_text(
        f"vault: {vault_dir}\n"
        "models:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: main\n"
        "search:\n  embedding_profile: null\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FATHOM_HOME", str(home))
    monkeypatch.delenv("FATHOM_VAULT", raising=False)
    v = Vault(vault_dir)
    v.init()
    for rel, text in {**PAGES, "wiki/index.md": INDEX}.items():
        p = vault_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    v.commit("seed")
    return home


def vault_of(home) -> Vault:
    return Vault(load_config(home).vault)


def groups(run) -> list[set[str]]:
    return sorted((set(t.members) for t in run.themes), key=lambda s: sorted(s))


def test_two_clusters_become_two_themes(home):
    run = themes.find_themes(vault_of(home))
    assert groups(run) == [
        {"2026-12-01-billing", "ana", "billing", "move-to-stripe", "rui"},
        {"contracts", "eva", "joao", "lake"},
    ]
    billing = next(t for t in run.themes if "billing" in t.members)
    assert billing.title == "Billing and Move to Stripe"
    assert billing.slug == "billing"
    assert billing.open_todos == 1
    assert billing.last.isoformat() == "2026-12-01"
    lake = next(t for t in run.themes if "lake" in t.members)
    assert lake.neighbours == {"billing": 1}
    # the same graph splits the same way
    assert groups(themes.find_themes(vault_of(home))) == groups(run)
    assert not vault_of(home).is_dirty()


def test_write_keeps_the_owners_text_and_title(home):
    v = vault_of(home)
    run = themes.refresh(v)
    assert run.commit
    tpage = v.root / "wiki/themes/billing.md"
    text = tpage.read_text()
    assert "type: theme" in text and "<!-- theme:start -->" in text
    assert "Runs across initiatives [[move-to-stripe]]; platforms [[billing]]" in text
    assert "- **Latest meetings:** [[2026-12-01-billing]]" in text
    assert (
        "- **Connects to:** [[data-contracts|Data contracts and Lake]] (1 link)" in text
    )
    index = (v.root / "wiki/index.md").read_text()
    assert (
        "## Themes" in index
        and "- [[billing|Billing and Move to Stripe]]: 5 pages" in index
    )
    # the owner renames it and writes a note; a new page joins
    tpage.write_text(
        text.replace("title: Billing and Move to Stripe", "title: Payments")
        + "\nMy note.\n"
    )
    (v.root / "wiki/people/lia.md").write_text(
        page("person", "Lia", ["billing", "ana", "rui"])
    )
    run2 = themes.refresh(v)
    assert {t.slug for t in run2.themes} == {"billing", "data-contracts"}
    text = tpage.read_text()
    assert "title: Payments" in text and "My note." in text
    assert "[[lia]]" in text
    assert "[[billing|Payments]]" in (v.root / "wiki/index.md").read_text()
    # nothing new: no commit
    assert themes.refresh(v).commit is None


def test_a_faded_theme_keeps_its_page(home):
    v = vault_of(home)
    themes.refresh(v)
    for rel in ("wiki/platforms/lake.md", "wiki/concepts/contracts.md"):
        (v.root / rel).unlink()
    run = themes.refresh(v)
    assert run.faded == ["wiki/themes/data-contracts.md"]
    assert themes.FADED in (v.root / "wiki/themes/data-contracts.md").read_text()


def test_theme_pages_do_not_count_as_links_for_health(home):
    v = vault_of(home)
    themes.refresh(v)
    texts = {
        p.relative_to(v.root).as_posix(): p.read_text()
        for p in (v.root / "wiki").rglob("*.md")
    }
    texts["wiki/people/solo.md"] = "---\ntype: person\n---\n# Solo\n"
    texts["wiki/themes/billing.md"] += "\n[[solo]]\n"
    assert "solo" in link_report(texts, []).orphans


def test_no_links_no_themes(tmp_path):
    v = Vault(tmp_path / "v")
    v.init()
    (v.root / "wiki/people").mkdir(parents=True, exist_ok=True)
    (v.root / "wiki/people/a.md").write_text(page("person", "A", []))
    assert themes.find_themes(v).themes == []


def test_schedule_cli_and_api(home):
    cfg = load_config(home)
    assert themes.wanted_schedule(cfg) == "15 2 * * *"
    r = runner.invoke(app, ["themes"])
    assert r.exit_code == 0, r.output
    assert "Billing and Move to Stripe" in r.output and "--write" in r.output
    r = runner.invoke(app, ["themes", "--write", "--json"])
    data = json.loads(r.output)
    assert data["commit"] and len(data["themes"]) == 2
    with TestClient(create_app(home, TOKEN)) as c:
        got = c.get("/api/themes", headers={"Authorization": f"Bearer {TOKEN}"}).json()
        assert {t["slug"] for t in got["themes"]} == {"billing", "data-contracts"}
        assert all(not t["new"] for t in got["themes"])
