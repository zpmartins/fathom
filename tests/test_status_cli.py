"""CLI tests for initiatives, platforms and people (offline)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core.status_pages import KINDS
from fathom.core.vault import Vault

runner = CliRunner()


def _page(kind, title, fm="", status="amber", cited=True, phase=None):
    head = f"---\ntype: {kind}\ntitle: {title}\n"
    if status:
        head += f"status: {status}\nstatus_reason: late\nstatus_date: 2026-12-01\n"
    head += "goal: Ship\n" + (f"phase: {phase}\n" if phase else "") + fm
    body = f"---\n# {title}\n\n"
    for s in KINDS[kind].sections:
        body += f"## {s}\n\n"
        if s == "Status":
            body += "Late, see [[sync]].\n\n" if cited else "Late.\n\n"
    return head + body


def _w(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    vault = tmp_path / "vault"
    home.mkdir()
    (home / "config.yaml").write_text(
        f"vault: {vault}\n"
        "models:\n  main: {provider: anthropic, model: x}\n"
        "orchestrator:\n  model: main\n  agents_dirs: []\n",
        encoding="utf-8",
    )
    Vault(vault).init()
    monkeypatch.setenv("FATHOM_HOME", str(home))
    monkeypatch.setenv("COLUMNS", "220")
    return SimpleNamespace(home=home, vault=vault)


def _seed(env):
    v = env.vault
    _w(v, "wiki/platforms/billing.md", _page("platform", "Billing"))
    _w(v, "wiki/platforms/crm.md", _page("platform", "CRM", cited=False))
    _w(
        v,
        "wiki/initiatives/cloud-migration.md",
        _page(
            "initiative", "Cloud migration", 'platforms: ["[[Billing]]", "[[CRM]]"]\n'
        ),
    )
    _w(
        v,
        "wiki/initiatives/old.md",
        _page("initiative", "Old effort", status="green", phase="closed"),
    )
    _w(
        v,
        "wiki/tasks.md",
        "- [x] A1 #initiative/cloud-migration #platform/billing ^a-a001\n"
        "- [ ] A2 #initiative/cloud-migration #platform/billing ^a-a002\n",
    )
    _w(
        v,
        "wiki/people/ana-silva.md",
        "---\ntype: person\ntitle: Ana Silva\nrole: PO\n---\n# Ana Silva\n",
    )
    _w(v, "wiki/people/bob.md", "---\ntype: person\ntitle: Bob\n---\n# Bob\n")
    fm = '---\ntype: platform\ntitle: Billing\nstatus: green\nstatus_reason: ok\nstatus_date: 2026-12-01\ngoal: g\nteam:\n  - {person: "[[Ana Silva]]", role: PO}\n---\n'
    text = (v / "wiki/platforms/billing.md").read_text()
    _w(v, "wiki/platforms/billing.md", fm + text.split("---\n", 2)[2])


def test_cli_initiatives_table_shows_state_counts(env):
    _seed(env)
    r = runner.invoke(app, ["initiatives"])
    assert r.exit_code == 0, r.output
    assert "Cloud migration" in r.output and "amber" in r.output
    assert "0/1/1" in r.output
    assert "Old effort" not in r.output
    r = runner.invoke(app, ["initiatives", "--all"])
    assert "Old effort" in r.output and "green" in r.output


def test_cli_platforms_table(env):
    _seed(env)
    r = runner.invoke(app, ["platforms"])
    assert r.exit_code == 0, r.output
    rows = {
        cells[0]: cells
        for cells in (
            [c.strip() for c in line.strip("│ ").split("│")]
            for line in r.output.splitlines()
            if line.startswith("│")
        )
    }
    assert rows["Billing"][1] == "green" and rows["Billing"][3] == "1"
    assert rows["CRM"][1] == "amber"


def test_cli_platform_show_hides_frontmatter_and_warns(env):
    _seed(env)
    r = runner.invoke(app, ["platform", "crm"])
    assert r.exit_code == 0, r.output
    assert "type: platform" not in r.output and "status_reason" not in r.output
    assert "# CRM" in r.output
    assert "no cited source" in r.output
    r = runner.invoke(app, ["platform", "billing"])
    assert "warning" not in r.output


def test_cli_initiative_show_and_missing(env):
    _seed(env)
    r = runner.invoke(app, ["initiative", "cloud-migration"])
    assert r.exit_code == 0 and "# Cloud migration" in r.output
    assert "type: initiative" not in r.output
    r = runner.invoke(app, ["initiative", "nope"])
    assert r.exit_code == 1 and "nope" in r.output
    r = runner.invoke(app, ["platform", "cloud-migration"])
    assert r.exit_code == 1


def test_cli_people_involved_in(env):
    _seed(env)
    r = runner.invoke(app, ["people"])
    assert r.exit_code == 0, r.output
    assert "Involved in" in r.output
    ana = next(line for line in r.output.splitlines() if "Ana Silva" in line)
    bob = next(line for line in r.output.splitlines() if "Bob" in line)
    assert ana.rstrip("│ ").endswith("1") and bob.rstrip("│ ").endswith("0")


def test_cli_projects_command_removed(env):
    for cmd in ("projects", "project"):
        r = runner.invoke(app, [cmd])
        assert r.exit_code != 0
        assert "No such command" in r.output
