"""The gardener: a change set it proposes and the owner accepts (F-029). Offline."""

from __future__ import annotations

import json
import os
import stat
from datetime import date

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import gardener
from fathom.core.claims import parse_claims
from fathom.core.config import load_config
from fathom.core.vault import Vault
from fathom.web.app import create_app

runner = CliRunner()
TOKEN = "test-token-123456"
TODAY = date(2026, 12, 15)
INDEX = """# Index

Catalog of wiki pages.

## Platforms

- [[billing]]: payments

## Code

<!-- code-index:start -->
<!-- code-index:end -->
"""
BILLING = """---
type: platform
title: Billing
summary: takes the money
---
# Billing

## Facts

- Storage spend is 20% over budget [[q3-invoice]] 📅 2026-10-02 ^c-old1
- Storage spend is 34% over budget [[q4-invoice]] 📅 2026-12-11 ^c-new1
- Billing runs on Postgres [[q3-invoice]] 📅 2026-10-02 ^c-pg01
"""
SOURCE = "---\ntype: source\ntitle: {t}\ndate: {d}\n---\n# {t}\n\nAbout [[billing]].\n"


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
    pages = {
        "wiki/index.md": INDEX,
        "wiki/platforms/billing.md": BILLING,
        "wiki/sources/q3-invoice.md": SOURCE.format(t="Q3 invoice", d="2026-10-02"),
        "wiki/sources/q4-invoice.md": SOURCE.format(t="Q4 invoice", d="2026-12-11"),
        "wiki/concepts/finops.md": (
            "---\ntype: concept\ntitle: FinOps\n---\n# FinOps\n\n"
            "Spending on cloud with care. See [[billing]].\n"
        ),
        "wiki/playbooks/on-call.md": (
            "---\ntype: playbook\ntitle: On call\n---\n# On call\n\n"
            "Who answers the pager, see [[finops]].\n"
        ),
    }
    for rel, text in pages.items():
        path = vault_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    v.commit("seed")
    return home


def vault_of(home) -> Vault:
    return Vault(load_config(home).vault)


def by_key(s: gardener.ChangeSet) -> dict[str, gardener.Change]:
    return {c.key: c for c in s.changes}


# -- what it proposes -------------------------------------------------------------


def test_propose_index_supersede_and_schema(home):
    s = gardener.propose(vault_of(home), TODAY)
    keys = by_key(s)
    assert "index:finops" in keys
    assert "index:on-call" in keys
    assert "index:billing" not in keys
    idx = keys["index:finops"]
    assert idx.op["heading"] == "Concepts"
    assert "+- [[finops]]: Spending on cloud with care. See billing." in idx.diff
    assert keys["index:on-call"].op["heading"] == gardener.OTHER_HEADING
    sup = keys["supersede:old1:new1"]
    assert sup.path == "wiki/platforms/billing.md"
    assert sup.op["new"] == (
        "- ~~Storage spend is 20% over budget~~ [[q3-invoice]] 📅 2026-10-02 "
        "(superseded by c-new1) ^c-old1"
    )
    assert "schema:type:playbook" in keys
    assert "schema:folder:playbooks" in keys
    # what the vault template already lists is never proposed
    assert not any(k.startswith("schema:type:concept") for k in keys)
    assert not any(k == "schema:folder:sources" for k in keys)
    # nothing is written
    assert not vault_of(home).is_dirty()


def test_strike_keeps_a_claim_that_parses_as_superseded():
    line = "  - Spend is 20% over [[a]], [[b]] 📅 2026-10-02 ^c-ab12"
    struck = gardener.strike(line, "cd34")
    assert struck == (
        "  - ~~Spend is 20% over~~ [[a]], [[b]] 📅 2026-10-02 (superseded by c-cd34) ^c-ab12"
    )
    (c,) = parse_claims(struck)
    assert c.superseded and c.superseded_by == "cd34" and c.text == "Spend is 20% over"
    assert c.sources == ["a", "b"]
    assert gardener.strike(struck, "zz99") is None  # already struck


def test_add_index_line_places_and_dedupes():
    text = "# Index\n\n## Concepts\n\n- [[a]]: one\n\n## Other\n\nfree text\n"
    out = gardener.add_index_line(text, "Concepts", "- [[b]]: two", "b")
    assert "- [[a]]: one\n- [[b]]: two\n\n## Other" in out
    assert gardener.add_index_line(out, "Concepts", "- [[b]]: two", "B") is None
    new = gardener.add_index_line(text, "Meetings", "- [[m]]", "m")
    assert new.endswith("free text\n\n## Meetings\n\n- [[m]]\n")
    empty = gardener.add_index_line(
        "# I\n\n## Concepts\n\n## Next\n", "Concepts", "- [[c]]", "c"
    )
    assert empty == "# I\n\n## Concepts\n\n- [[c]]\n\n## Next\n"


def test_add_folder_lines_up_with_the_layout():
    schema = (
        "```\nwiki/\n  sources/             one summary page\n"
        "graph/                 GENERATED\n```\n"
    )
    out = gardener.add_folder(schema, "playbooks", 2)
    line = next(x for x in out.splitlines() if "playbooks/" in x)
    assert line.index("2 pages") == schema.splitlines()[2].index("one summary")
    assert gardener.add_folder(out, "playbooks", 2) is None


# -- the stored set and the answer ----------------------------------------------


def test_run_stores_a_private_set_and_a_new_run_replaces_it(home):
    s1 = gardener.run(home, vault_of(home), TODAY)
    path = home / gardener.STATE_FILE
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert gardener.current(home).id == s1.id
    s2 = gardener.run(home, vault_of(home), TODAY)
    assert gardener.current(home).id == s2.id != s1.id
    st = gardener.state(home)
    assert st["history"][0]["id"] == s1.id
    assert st["history"][0]["status"] == "replaced"
    with pytest.raises(gardener.GardenerError):
        gardener.answer(home, vault_of(home), s1.id, True)


def test_accept_applies_all_but_skipped_in_one_commit(home):
    v = vault_of(home)
    s = gardener.run(home, v, TODAY)
    head = v.head()
    done = gardener.answer(
        home, v, s.id, True, skip=["schema:type:playbook"], today=TODAY
    )
    assert done.status == "accepted"
    assert "schema:type:playbook" in done.skipped
    assert done.commit and done.commit != head
    assert not v.is_dirty()
    index = (v.root / "wiki/index.md").read_text()
    assert "- [[finops]]: Spending on cloud" in index
    assert "## Concepts" in index and "## Other pages" in index
    billing = (v.root / "wiki/platforms/billing.md").read_text()
    assert "~~Storage spend is 20% over budget~~" in billing
    assert "(superseded by c-new1) ^c-old1" in billing
    schema = (v.root / "AGENTS.md").read_text()
    assert "  playbooks/" in schema
    assert "| playbook" not in schema
    assert "garden | " in (v.root / "wiki/log.md").read_text()
    assert gardener.current(home) is None
    # a left-out change is never proposed again; the applied ones are done
    again = gardener.run(home, v, TODAY)
    assert not again.changes
    assert gardener.reset(home) == 1
    assert [c.key for c in gardener.run(home, v, TODAY).changes] == [
        "schema:type:playbook"
    ]


def test_accept_keeps_an_edit_made_meanwhile_and_skips_what_no_longer_applies(home):
    v = vault_of(home)
    s = gardener.run(home, v, TODAY)
    billing = v.root / "wiki/platforms/billing.md"
    billing.write_text(
        billing.read_text().replace("20% over budget", "21% over budget")
        + "\nOwner note.\n"
    )
    index = v.root / "wiki/index.md"
    index.write_text(index.read_text() + "\nHand-written line.\n")
    done = gardener.answer(home, v, s.id, True, today=TODAY)
    assert "supersede:old1:new1" in done.skipped
    assert "Owner note." in billing.read_text()
    assert "21% over budget" in billing.read_text()
    text = index.read_text()
    assert "Hand-written line." in text and "[[finops]]" in text


def test_reject_declines_every_change(home):
    v = vault_of(home)
    s = gardener.run(home, v, TODAY)
    head = v.head()
    done = gardener.answer(home, v, s.id, False)
    assert done.status == "rejected"
    assert v.head() == head
    assert not gardener.run(home, v, TODAY).changes
    assert gardener.current(home) is None


def test_a_busy_vault_keeps_the_set_waiting(home, monkeypatch):
    from fathom.core.worklog import VaultBusy

    v = vault_of(home)
    s = gardener.run(home, v, TODAY)

    def busy(self, on_wait=None):
        raise VaultBusy("busy")

    monkeypatch.setattr(Vault, "lock", busy)
    with pytest.raises(VaultBusy):
        gardener.answer(home, v, s.id, True)
    assert gardener.current(home).id == s.id


def test_a_broken_state_file_holds_nothing(home):
    (home / gardener.STATE_FILE).write_text("{not json")
    assert gardener.current(home) is None
    (home / gardener.STATE_FILE).write_text(json.dumps({"current": {"id": 3}}))
    assert gardener.state(home)["current"] is None


# -- the schedule, the CLI and the web API ---------------------------------------


def test_schedule_is_on_by_default(home):
    cfg = load_config(home)
    assert gardener.wanted_schedule(cfg) == "30 2 * * *"
    cfg.gardener.enabled = False
    assert gardener.wanted_schedule(cfg) is None


def test_scheduled_run_notifies_with_counts_only(home, monkeypatch):
    sent = []
    monkeypatch.setattr(
        "fathom.core.notify.send", lambda *a, **k: sent.append(k.get("text"))
    )
    gardener.scheduled_run(home)
    assert gardener.current(home) is not None
    assert sent and "proposes" in sent[0] and "finops" not in sent[0]


def test_cli_run_show_accept(home):
    r = runner.invoke(app, ["garden", "run"])
    assert r.exit_code == 0, r.output
    assert "index:finops" in r.output
    sid = gardener.current(home).id
    r = runner.invoke(app, ["garden", "show", "--diff"])
    assert "+- [[finops]]" in r.output
    r = runner.invoke(app, ["garden", "accept", "g-00000000"])
    assert r.exit_code == 1
    r = runner.invoke(app, ["garden", "accept", sid, "--skip", "index:on-call"])
    assert r.exit_code == 0, r.output
    assert "accepted" in r.output and "1 left out" in r.output
    r = runner.invoke(app, ["garden", "show", "--json"])
    assert json.loads(r.output) is None


def test_web_api(home):
    with TestClient(create_app(home, TOKEN)) as c:
        h = {"Authorization": f"Bearer {TOKEN}"}
        assert c.get("/api/gardener", headers=h).json()["current"] is None
        cur = c.post("/api/gardener/run", headers=h).json()["current"]
        assert any(x["key"] == "index:finops" for x in cur["changes"])
        got = c.get("/api/gardener", headers=h).json()
        assert got["current"]["id"] == cur["id"]
        r = c.post("/api/gardener/g-00000000", headers=h, json={"decision": "accept"})
        assert r.status_code == 409
        r = c.post(f"/api/gardener/{cur['id']}", headers=h, json={"decision": "reject"})
        assert r.status_code == 200 and r.json()["status"] == "rejected"
        assert c.get("/api/gardener", headers=h).json()["declined"] == len(
            cur["changes"]
        )


def test_a_tampered_set_never_writes_outside_the_wiki(home):
    v = vault_of(home)
    s = gardener.run(home, v, TODAY)
    path = home / gardener.STATE_FILE
    data = json.loads(path.read_text())
    for c in data["current"]["changes"]:
        c["path"] = "../outside.md"
    path.write_text(json.dumps(data))
    done = gardener.answer(home, v, s.id, True, today=TODAY)
    assert not done.applied and len(done.skipped) == len(s.changes)
    assert not (v.root.parent / "outside.md").exists()
