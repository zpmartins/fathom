"""refresh_derived and Vault.changed_paths (Task 12). Offline."""

from __future__ import annotations

import subprocess
from datetime import date

import pytest

from fathom.core import derived
from fathom.core.derived import refresh_derived
from fathom.core.vault import Vault

TODAY = date(2026, 12, 4)


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "vault")
    v.init()
    return v


def _w(v: Vault, rel: str, text: str) -> None:
    p = v.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def test_changed_paths_untracked_dirs_and_renames(vault):
    _w(vault, "wiki/a.md", "a\n")
    vault.commit("a")
    subprocess.run(
        ["git", "mv", "wiki/a.md", "wiki/b b.md"], cwd=vault.root, check=True
    )
    _w(vault, "wiki/new/dir/c.md", "c\n")
    assert vault.changed_paths() == {"wiki/a.md", "wiki/b b.md", "wiki/new/dir/c.md"}


def test_changed_paths_clean_is_empty(vault):
    assert vault.changed_paths() == set()


def test_nothing_under_wiki_does_nothing(vault):
    assert refresh_derived(vault, {"raw/x.md", "wiki/actions.md"}, TODAY) == []
    assert not (vault.root / "graph" / "graph.json").exists()


def test_step_failure_becomes_warning(vault, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("nope")

    monkeypatch.setattr(derived, "build_graph", boom)
    w = refresh_derived(vault, {"wiki/x.md"}, TODAY)
    assert "graph failed: nope" in w


def test_malformed_markers_are_surfaced(vault):
    _w(
        vault,
        "wiki/initiatives/atlas.md",
        "---\ntype: initiative\n---\n<!-- graph:start -->\n",
    )
    _w(
        vault,
        "wiki/platforms/billing.md",
        "---\ntype: platform\n---\n<!-- profile:end -->\n<!-- actions:start -->\n",
    )
    _w(
        vault,
        "wiki/platforms/crm.md",
        "---\ntype: platform\n---\n<!-- initiatives:end -->\n<!-- meetings:start -->\n",
    )
    _w(vault, "wiki/people/ana.md", "# Ana\n<!-- involvement:start -->\n")
    _w(
        vault,
        "wiki/overview.md",
        "# O\n<!-- portfolio-platforms:end -->\n<!-- portfolio-initiatives:start -->\n",
    )
    w = refresh_derived(vault, {"wiki/initiatives/atlas.md"}, TODAY)
    assert "[[atlas]]: malformed graph block markers; not regenerated" in w
    assert "[[billing]]: malformed profile block markers; not regenerated" in w
    assert "[[billing]]: malformed actions block markers; not regenerated" in w
    assert "[[ana]]: malformed involvement block markers; not regenerated" in w
    assert (
        "[[overview]]: malformed portfolio-platforms block markers; not regenerated"
        in w
    )
    assert "[[crm]]: malformed initiatives block markers; not regenerated" in w
    assert "[[crm]]: malformed meetings block markers; not regenerated" in w
    assert (
        "[[overview]]: malformed portfolio-initiatives block markers; not regenerated"
        in w
    )


def test_hand_edited_actions_warns(vault):
    _w(vault, "wiki/x.md", "- [ ] do it ^a-aaaaaa\n")
    refresh_derived(vault, {"wiki/x.md"}, TODAY)
    p = vault.root / "wiki/actions.md"
    p.write_text(p.read_text() + "\nhand\n", encoding="utf-8")
    w = refresh_derived(vault, {"wiki/x.md"}, TODAY)
    assert any("edited by hand" in x for x in w)


def test_status_check_problems_are_prefixed(vault):
    _w(
        vault,
        "wiki/initiatives/atlas.md",
        "---\ntype: initiative\nstatus: red\n---\n# A\n",
    )
    _w(vault, "wiki/platforms/crm.md", "---\ntype: platform\nstatus: red\n---\n# C\n")
    w = refresh_derived(
        vault, {"wiki/initiatives/atlas.md", "wiki/platforms/crm.md"}, TODAY
    )
    assert "[[atlas]]: status_reason is missing" in w
    assert "[[crm]]: status_reason is missing" in w


def test_mismatch_warning_when_only_a_task_page_changed(vault):
    _w(
        vault,
        "wiki/initiatives/atlas.md",
        "---\ntype: initiative\nplatforms: ['[[billing]]']\n---\n# A\n",
    )
    _w(vault, "wiki/platforms/billing.md", "---\ntype: platform\n---\n# B\n")
    _w(vault, "wiki/platforms/crm.md", "---\ntype: platform\n---\n# C\n")
    refresh_derived(vault, {"wiki/initiatives/atlas.md"}, TODAY)
    vault.commit("seed")
    _w(vault, "wiki/meet.md", "- [ ] T #initiative/atlas #platform/crm ^a-m001\n")
    w = refresh_derived(vault, {"wiki/meet.md"}, TODAY)
    assert "[[atlas]]: task tagged [[crm]] but crm is not in platforms" in w


def test_cli_prints_warnings_escaped():
    import io

    from rich.console import Console

    from fathom.cli.interact import print_warnings
    from fathom.core.session import SessionResult

    buf = io.StringIO()
    res = SessionResult(None, None, None, warnings=["[[atlas]]: bad [x]"])
    print_warnings(Console(file=buf, force_terminal=False), res)
    assert "! [[atlas]]: bad [x]" in buf.getvalue()


def test_malformed_warning_survives_later_failure(vault, monkeypatch):
    _w(
        vault,
        "wiki/platforms/atlas.md",
        "---\ntype: platform\n---\n<!-- graph:start -->\n",
    )

    def boom(*a, **k):
        raise RuntimeError("late")

    monkeypatch.setattr(derived, "update_status_diagrams", boom)
    w = refresh_derived(vault, {"wiki/x.md"}, TODAY)
    assert "[[atlas]]: malformed graph block markers; not regenerated" in w
    assert "graph failed: late" in w
