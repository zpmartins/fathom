"""Repositories as sources (F-026): extraction, pages, sync, tools, CLI. Offline."""

# ruff: noqa: F811
from __future__ import annotations

import json
import os
import subprocess
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_mcp_agents import fathom_env  # noqa: F401
from typer.testing import CliRunner

from fathom.cli.app import app
from fathom.core import code
from fathom.core.claims import check_claims
from fathom.core.config import ConfigError, load_config
from fathom.core.health import link_report, measure
from fathom.core.registry import _CORE_TOOL_MAP
from fathom.core.tools import make_core_tools
from fathom.core.vault import Vault

runner = CliRunner()
SECRET = "sk-live-TOPSECRET-123456"

FILES = {
    "README.md": "# Billing\n\n![badge](x)\n\nCharges customers every month.\n\nMore.\n",
    "pyproject.toml": (
        '[project]\nname = "billing"\ndescription = "Billing service"\n'
        'dependencies = ["fastapi>=0.1", "stripe[async]", "pydantic"]\n'
    ),
    "web/package.json": '{"name": "billing-web", "dependencies": {"react": "1"}}',
    "CODEOWNERS": "* @ana\n/src/billing/payments/ @joao @ana\n",
    "src/billing/__init__.py": '"""Billing: invoices and payments."""\n',
    "src/billing/payments/__init__.py": "",
    "src/billing/payments/charge.py": (
        '"""Charge customers."""\n'
        "from ..invoices.model import Invoice\n"
        f'KEY = "{SECRET}"\n\n\n'
        "class Charger:\n"
        '    """Charges one card."""\n\n\n'
        "def _private():\n    pass\n\n\n"
        "async def charge(invoice):\n"
        '    """Charge an invoice."""\n'
    ),
    "src/billing/invoices/__init__.py": "",
    "src/billing/invoices/model.py": (
        "import billing.payments.charge\n\n\nclass Invoice:\n    pass\n"
    ),
    "web/src/app.ts": "import { x } from './lib/util';\nexport function start() {}\n",
    "web/src/lib/util.ts": "export const x = 1;\nexport class Helper {}\n",
    "tests/test_charge.py": "def test_charge():\n    pass\n",
    "docs/adr/0001-stripe.md": "# Use Stripe\n\nStatus: Accepted\n",
    "api/openapi.yaml": "openapi: 3.0.0\npaths:\n  /invoices:\n    get: {}\n    post: {}\n",
    "node_modules/x/index.js": "export function hidden() {}\n",
}


def git(repo: Path, *args: str, author: str = "Ana Silva", days_ago: int = 1) -> None:
    when = datetime.combine(date.today() - timedelta(days=days_ago), time(12))
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": author,
        "GIT_AUTHOR_EMAIL": "a@example.com",
        "GIT_COMMITTER_NAME": author,
        "GIT_COMMITTER_EMAIL": "a@example.com",
        "GIT_AUTHOR_DATE": when.isoformat(),
        "GIT_COMMITTER_DATE": when.isoformat(),
    }
    subprocess.run(
        ["git", "-C", str(repo), *args], check=True, env=env, capture_output=True
    )


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "billing"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    write(r, FILES)
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "BIL-7 first cut", days_ago=30)
    return r


def masked(s: str) -> str:
    return s.replace(SECRET, "***")


# -- pure functions ------------------------------------------------------------


def test_modules():
    files = [
        "src/pkg/a/x.py",
        "src/pkg/b/y.py",
        "src/pkg/__init__.py",
        "web/src/screens/s.tsx",
        "web/src/main.ts",
        "web/vite.config.ts",
        "tests/t.py",
        "setup.py",
        "README.md",
        "services/auth/main.go",
    ]
    mods = code.group_modules(files)
    assert mods == {
        "": ["setup.py"],
        "services/auth": ["services/auth/main.go"],
        "src/pkg": ["src/pkg/__init__.py"],
        "src/pkg/a": ["src/pkg/a/x.py"],
        "src/pkg/b": ["src/pkg/b/y.py"],
        "tests": ["tests/t.py"],
        "web": ["web/vite.config.ts"],
        "web/src": ["web/src/main.ts"],
        "web/src/screens": ["web/src/screens/s.tsx"],
    }
    assert (
        code.module_slug("") == "root" and code.module_slug("src/Pkg_a") == "src-pkg-a"
    )


def test_too_many_modules_are_folded(monkeypatch):
    monkeypatch.setattr(code, "MAX_MODULES", 3)
    files = [f"pkg{i}/sub/f.py" for i in range(2)] + [
        f"app/m{i}/f.py" for i in range(4)
    ]
    assert len(code.group_modules(files)) <= 3 or all(
        "/" not in k for k in code.group_modules(files)
    )


def test_symbols_and_imports():
    syms, imps, doc = code.python_facts(FILES["src/billing/payments/charge.py"], "c.py")
    assert [(s.name, s.kind, s.line, s.doc) for s in syms] == [
        ("Charger", "class", 6, "Charges one card."),
        ("charge", "function", 14, "Charge an invoice."),
    ]
    assert ("invoices.model", 2) in imps and doc == "Charge customers."
    assert code.python_facts("def (:", "x.py") == ([], [], "")
    ts = code.regex_symbols(
        "export default async function go() {}\nexport type T = 1", "a.ts"
    )
    assert [(s.name, s.kind) for s in ts] == [("go", "function"), ("T", "type")]
    go = code.regex_symbols(
        "func (s *S) Run() {}\ntype Store struct {}\nfunc low() {}", "a.go"
    )
    assert [(s.name, s.kind) for s in go] == [("Run", "function"), ("Store", "struct")]
    java = code.regex_symbols(
        "public final class Billing {}\nclass Hidden {}", "A.java"
    )
    assert [s.name for s in java] == ["Billing"]
    kt = code.regex_symbols("data class Bill(val x: Int)\nfun pay() {}", "a.kt")
    assert [s.name for s in kt] == ["Bill", "pay"]


def test_manifests_and_documents():
    assert code.manifest_facts("pyproject.toml", FILES["pyproject.toml"]) == (
        "Python",
        ["fastapi", "stripe", "pydantic"],
        "billing",
        "Billing service",
    )
    assert code.manifest_facts("requirements.txt", "# c\nrequests==2\n-e .\nflask\n")[
        1
    ] == [
        "requests",
        "flask",
    ]
    assert code.manifest_facts("x/package.json", "[]") == ("JavaScript", [], "", "")
    go = code.manifest_facts(
        "go.mod", "module acme/x\n\nrequire (\n  github.com/a/b v1.2.0\n)\n"
    )
    assert go == ("Go", ["github.com/a/b"], "acme/x", "")
    pom = "<project><parent><artifactId>p</artifactId></parent><artifactId>svc</artifactId>"
    pom += "<dependency><groupId>g</groupId><artifactId>lib</artifactId></dependency></project>"
    assert code.manifest_facts("pom.xml", pom)[1:3] == (["lib"], "svc")
    cargo = '[package]\nname = "r"\n[dependencies]\nserde = "1"\n'
    assert code.manifest_facts("Cargo.toml", cargo)[:3] == ("Rust", ["serde"], "r")
    assert code.manifest_facts("pyproject.toml", "not = [toml") == (
        "Python",
        [],
        "",
        "",
    )
    assert code.openapi_facts(FILES["api/openapi.yaml"]) == [
        "GET /invoices",
        "POST /invoices",
    ]
    assert code.openapi_facts("a: 1") == [] and code.openapi_facts(": :") == []
    assert code.adr_facts(FILES["docs/adr/0001-stripe.md"]) == (
        "Use Stripe",
        "Accepted",
    )
    assert code.readme_summary(FILES["README.md"]) == "Charges customers every month."
    rules = code.codeowners(FILES["CODEOWNERS"])
    assert code.owners_of("src/billing/payments", rules) == ["@joao", "@ana"]
    assert code.owners_of("src/billing/invoices", rules) == ["@ana"]
    assert code.owners_of("", []) == []


# -- extraction and sync -------------------------------------------------------


def test_extract(repo):
    sha = code.resolve(repo)
    facts = code.extract(repo, "billing", sha, mask=masked)
    assert set(facts.modules) == {
        "src/billing",
        "src/billing/invoices",
        "src/billing/payments",
        "tests",
        "web/src",
        "web/src/lib",
    }
    pay = facts.modules["src/billing/payments"]
    assert pay.imports == {"src/billing/invoices"}
    assert facts.modules["src/billing/invoices"].imports == {"src/billing/payments"}
    assert facts.modules["web/src"].imports == {"web/src/lib"}
    assert facts.modules["web/src/lib"].used_by == {"web/src"}
    assert [s.name for s in pay.symbols] == ["Charger", "charge"]
    assert pay.owners == ["@joao", "@ana"] and pay.commits == 1
    assert facts.dependencies == {
        "Python": ["fastapi", "pydantic", "stripe"],
        "JavaScript": ["react"],
    }
    assert (
        facts.package == "billing" and facts.summary == "Charges customers every month."
    )
    assert facts.interfaces == [
        ("api/openapi.yaml", ["GET /invoices", "POST /invoices"])
    ]
    assert facts.decisions == [("docs/adr/0001-stripe.md", "Use Stripe", "Accepted")]
    assert facts.work_items == {"BIL-7": 1} and facts.authors == {"Ana Silva": 1}
    assert facts.tests == 1 and facts.languages["Python"] == 6
    # node_modules is never read
    assert not any(
        "hidden" == s.name for m in facts.modules.values() for s in m.symbols
    )


def test_resolve_errors(tmp_path, repo):
    with pytest.raises(code.CodeError, match="not a folder"):
        code.resolve(tmp_path / "nope")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(code.CodeError, match="git clone"):
        code.resolve(empty)
    with pytest.raises(code.CodeError, match="invalid branch"):
        code.resolve(repo, "--output=x")
    with pytest.raises(code.CodeError):
        code.resolve(repo, "no-such-branch")


@pytest.fixture
def vault(tmp_path):
    v = Vault(tmp_path / "vault")
    v.init()
    write(
        v.root,
        {"wiki/index.md": "# Index\n", "wiki/platforms/billing.md": "# Billing\n"},
    )
    v.commit("start")
    return v


def rc(repo: Path, **kw):
    return SimpleNamespace(
        path=repo,
        platform=kw.get("platform", "billing"),
        branch=kw.get("branch"),
        url=kw.get("url", "https://git.example.com/acme/billing"),
    )


def test_sync_writes_pages_and_keeps_prose(tmp_path, repo, vault):
    home = tmp_path / "home"
    r = code.sync_repo(home, vault, "billing", rc(repo), mask=masked)
    assert not r.unchanged and r.commit and r.modules == 6 and r.removed == []
    root = vault.root
    page = root / "wiki/code/billing/billing-repo.md"
    text = page.read_text()
    assert "type: repository" in text and "Charges customers every month." in text
    assert "| [[billing-mod-src-billing-payments]] |" in text
    assert (
        "```mermaid" in text
        and "m_src_billing_payments --> m_src_billing_invoices" in text
    )
    assert "Platform: [[billing]]" in text and "`GET /invoices`" in text
    assert "https://git.example.com/acme/billing/blob/" in text
    mod = (root / "wiki/code/billing/billing-mod-src-billing-payments.md").read_text()
    assert "`Charger` (class)" in mod and "#L6" in mod and "BIL-7" in mod
    assert "**Uses:** [[billing-mod-src-billing-invoices|src/billing/invoices]]" in mod
    assert SECRET not in "".join(p.read_text() for p in root.rglob("*.md"))
    assert "<!-- code-index:start -->" in (root / "wiki/index.md").read_text()
    assert "code-sync | billing at" in (root / "wiki/log.md").read_text()
    assert set(r.explain) == set(r.written)
    assert not vault.is_dirty()

    # same commit: nothing to do
    again = code.sync_repo(home, vault, "billing", rc(repo), mask=masked)
    assert again.unchanged and again.commit is None

    # the owner writes prose; a new commit changes one module and drops tests
    edited = mod.replace("Charge customers.", "Takes payments through Stripe.", 1)
    (root / "wiki/code/billing/billing-mod-src-billing-payments.md").write_text(edited)
    write(repo, {"src/billing/invoices/model.py": "class Invoice:\n    pass\n"})
    git(repo, "rm", "-q", "tests/test_charge.py")
    git(repo, "commit", "-qam", "BIL-9 drop import", author="Joao Costa")
    r2 = code.sync_repo(home, vault, "billing", rc(repo), mask=masked)
    assert r2.previous == r.sha and r2.sha != r.sha
    assert r2.removed == ["wiki/code/billing/billing-mod-tests.md"]
    assert "wiki/code/billing/billing-mod-src-billing-invoices.md" in r2.explain
    # payments' files did not change, but who uses it did: block rewritten, not explained
    assert "wiki/code/billing/billing-mod-src-billing-payments.md" in r2.written
    assert "wiki/code/billing/billing-mod-src-billing-payments.md" not in r2.explain
    pay = (root / "wiki/code/billing/billing-mod-src-billing-payments.md").read_text()
    assert "Takes payments through Stripe." in pay and "Used by" not in pay
    gone = (root / "wiki/code/billing/billing-mod-tests.md").read_text()
    assert "status: removed" in gone and "No longer in the repository" in gone
    assert "(from " in (root / "wiki/log.md").read_text()
    full = code.sync_repo(home, vault, "billing", rc(repo), full=True, mask=masked)
    # --full: nothing to rewrite, but every page is given to the agent again
    assert not full.unchanged and full.written == [] and len(full.explain) == 6


def test_a_broken_block_is_an_error(tmp_path, repo, vault):
    home = tmp_path / "home"
    code.sync_repo(home, vault, "billing", rc(repo))
    p = vault.root / "wiki/code/billing/billing-repo.md"
    p.write_text(p.read_text() + "\n<!-- code:start -->\n")
    with pytest.raises(code.CodeError, match="duplicate"):
        code.sync_repo(home, vault, "billing", rc(repo), full=True)


def test_page_names_never_clash(tmp_path):
    keys = ["", "repo", "src/a_b", "src/a-b"]
    stems = code.module_stems("t", keys)
    assert code.repo_page_stem("t") not in stems.values()
    assert len(set(stems.values())) == 4
    assert stems["src/a-b"] == "t-mod-src-a-b" and stems["src/a_b"] == "t-mod-src-a-b-2"


def test_links_follow_the_code_host():
    u = code.file_url
    assert u("https://github.com/a/b", "s", "x/y.py", 3) == (
        "https://github.com/a/b/blob/s/x/y.py#L3"
    )
    assert u("https://gitlab.example.com/a/b", "s", "y.py", 3).endswith(
        "/-/blob/s/y.py#L3"
    )
    assert u("https://bitbucket.org/a/b", "s", "y.py", 3).endswith(
        "/src/s/y.py#lines-3"
    )
    bbs = u("https://git.acme.com/projects/X/repos/y", "s", "y.py", 3)
    assert bbs == "https://git.acme.com/projects/X/repos/y/browse/y.py?at=s#3"
    az = u("https://dev.azure.com/o/p/_git/r", "s", "a b.py")
    assert az == "https://dev.azure.com/o/p/_git/r?path=/a%20b.py&version=GCs"


def test_text_from_the_repository_is_inert(tmp_path, vault):
    r = tmp_path / "odd"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    write(
        r,
        {
            "README.md": "# X\n\nSee [[nowhere]] and <!-- code:end --> here.\n",
            "pkg/mod.py": (
                '"""Links [[x|y]] and <!-- code:start --> in a docstring."""\n'
                'def f():\n    """Returns [[z]]."""\n'
            ),
            "repo/x.py": "",
        },
    )
    git(r, "add", "-A")
    git(r, "commit", "-qm", "one", author="[[Mallory]]")
    home = tmp_path / "home"
    res = code.sync_repo(home, vault, "odd", rc(r, platform=None, url=None))
    for p in res.written:
        text = (vault.root / p).read_text()
        assert (
            "[[nowhere]]" not in text and "[[x|y]]" not in text and "[[z]]" not in text
        )
        assert "[[Mallory]]" not in text
        block = "code-analysis" if p.endswith("-analysis.md") else "code"
        assert text.count(f"<!-- {block}:start -->") == 1
        assert text.count(f"<!-- {block}:end -->") == 1
    # the folder named repo/ has its own page; the repository page is intact
    assert "wiki/code/odd/odd-mod-repo.md" in res.written
    assert "type: repository" in (vault.root / "wiki/code/odd/odd-repo.md").read_text()
    git(r, "commit", "-q", "--allow-empty", "-m", "two")
    assert code.sync_repo(home, vault, "odd", rc(r, platform=None, url=None)).commit


def test_a_changed_binding_rewrites_the_pages(tmp_path, repo, vault):
    home = tmp_path / "home"
    code.sync_repo(home, vault, "billing", rc(repo, url=None))
    again = code.sync_repo(
        home, vault, "billing", rc(repo, url="https://github.com/a/b")
    )
    assert not again.unchanged
    page = (vault.root / "wiki/code/billing/billing-repo.md").read_text()
    assert "https://github.com/a/b/blob/" in page


def test_a_failed_sync_leaves_the_vault_as_it_was(tmp_path, repo, vault):
    home = tmp_path / "home"
    code.sync_repo(home, vault, "billing", rc(repo))
    gone = vault.root / "wiki/code/billing/billing-mod-tests.md"
    gone.write_text(gone.read_text() + "<!-- code:end -->\n")
    vault.commit("hand edit")
    git(repo, "rm", "-q", "tests/test_charge.py")
    write(repo, {"src/billing/new.py": "x = 1\n"})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "drop tests")
    before = vault.head()
    with pytest.raises(code.CodeError, match="billing-mod-tests"):
        code.sync_repo(home, vault, "billing", rc(repo))
    assert vault.head() == before and not vault.is_dirty()
    cfg = SimpleNamespace(
        vault=vault.root, code=SimpleNamespace(repos={"billing": rc(repo)})
    )
    out = code.sync_all(home, cfg)
    assert isinstance(out[0][1], str) and "billing-mod-tests" in out[0][1]


def test_code_pages_are_dated_by_their_commit(tmp_path, repo, vault):
    code.sync_repo(tmp_path / "home", vault, "billing", rc(repo))
    texts = {
        p.relative_to(vault.root).as_posix(): p.read_text()
        for p in (vault.root / "wiki").rglob("*.md")
    }
    # a fact from 10 days ago; the code was read today but last changed 30 days ago
    ten = date.today() - timedelta(days=10)
    texts["wiki/platforms/billing.md"] = (
        f"# Billing\n- Billing charges customers every month [[m]] 📅 {ten} ^c-bl01\n"
    )
    texts["wiki/meetings/m.md"] = f"---\ndate: {ten}\n---\n"
    kinds = {f.kind for f in check_claims(texts, set(), date.today()).findings}
    assert "newer-source" not in kinds


def test_read_at(repo):
    sha = code.resolve(repo)
    out = code.read_at(repo, sha, "src/billing/payments/charge.py", 2, 3, mask=masked)
    assert "lines 2-3 of" in out and 'KEY = "***"' in out and "class" not in out
    long = code.read_at(repo, sha, "/README.md", 1, 10_000)
    assert "README.md at" in long
    secretish = (".env", "a/.aws/x", "k.pem", "config/secrets.yaml", "id_rsa")
    for bad in ("../etc/passwd", "", "-x", "missing.py", *secretish):
        with pytest.raises(code.CodeError):
            code.read_at(repo, sha, bad)
    (repo / "bin.dat").write_bytes(b"\0\1\2")
    git(repo, "add", "bin.dat")
    git(repo, "commit", "-qm", "binary")
    with pytest.raises(code.CodeError, match="binary"):
        code.read_at(repo, code.resolve(repo), "bin.dat")


# -- health, claims ------------------------------------------------------------


def test_module_pages_need_no_index_line_and_code_is_evidence(tmp_path, repo, vault):
    code.sync_repo(tmp_path / "home", vault, "billing", rc(repo))
    texts = {
        p.relative_to(vault.root).as_posix(): p.read_text()
        for p in (vault.root / "wiki").rglob("*.md")
    }
    found = link_report(texts, [])
    assert "billing-repo" not in found.not_in_index
    assert not any(s.startswith("billing-mod-") for s in found.not_in_index)
    texts["wiki/platforms/billing.md"] = (
        f"# Billing\n- Payments use Stripe [[billing-repo]] 📅 {date.today()} ^c-st01\n"
    )
    assert check_claims(texts, set(), date.today()).findings == []
    h = measure(texts, [], date.today())
    assert "code" not in h.by_folder  # code pages are records, not subjects


# -- config, tools, CLI --------------------------------------------------------


def test_config_validation(fathom_env):
    cfg = fathom_env.home / "config.yaml"
    base = cfg.read_text()
    for bad in (
        "code:\n  repos:\n    Bad_Name: {path: /x}\n",
        "code:\n  repos:\n    ok: {path: /x, url: 'http://x'}\n",
        "code:\n  repos:\n    ok: {path: /x, url: 'https://tok@x/y'}\n",
        "code:\n  schedule: 'not cron'\n",
        "code:\n  repos:\n    ok: {path: /x, nope: 1}\n",
    ):
        cfg.write_text(base + bad)
        with pytest.raises(ConfigError):
            load_config(fathom_env.home)


def test_tools(fathom_env, repo):
    env = fathom_env
    home = env.home
    tools = make_core_tools(Vault(env.vault), home=home)
    assert tools["code_status"].invoke({}).startswith("No repositories")
    code.bind_repo(home, "billing", repo, url="https://git.example.com/a/b")
    assert "not read yet" in tools["code_status"].invoke({})
    assert "has not been read yet" in tools["code_read"].invoke(
        {"repo": "billing", "path": "README.md"}
    )
    code.sync_all(home, load_config(home))
    status = tools["code_status"].invoke({})
    assert "[[billing-repo]]" in status and "6 modules" in status
    out = tools["code_read"].invoke(
        {"repo": "billing", "path": "README.md", "end_line": 2}
    )
    assert "# Billing" in out
    assert tools["code_read"].invoke({"repo": "nope", "path": "x"}).startswith("Error")
    assert (
        tools["code_read"]
        .invoke({"repo": "billing", "path": "../x"})
        .startswith("Error")
    )
    assert _CORE_TOOL_MAP["code"] == ("code_status", "code_read", "code_analysis")


def test_cli(fathom_env, repo, monkeypatch):
    env = fathom_env
    (env.vault / "wiki" / "platforms").mkdir(parents=True, exist_ok=True)
    (env.vault / "wiki" / "platforms" / "billing.md").write_text("# Billing\n")
    assert runner.invoke(app, ["code", "sync"]).exit_code == 1  # nothing bound
    r = runner.invoke(app, ["code", "add", str(repo), "--platform", "nope"])
    assert r.exit_code == 1 and "no platform page" in r.output
    r = runner.invoke(app, ["code", "add", str(env.vault.parent / "nothing")])
    assert r.exit_code == 1
    r = runner.invoke(app, ["code", "add", str(repo), "--platform", "billing"])
    assert r.exit_code == 0, r.output
    assert "bound billing at" in r.output
    assert load_config(env.home).code.repos["billing"].platform == "billing"
    r = runner.invoke(app, ["code", "list"])
    assert "billing:" in r.output and "not read yet" in r.output
    r = runner.invoke(app, ["code", "sync"])
    assert r.exit_code == 0 and "6 modules" in r.output
    r = runner.invoke(app, ["code", "sync", "--json"])
    assert json.loads(r.output)["synced"][0]["unchanged"] is True
    rows = json.loads(runner.invoke(app, ["code", "list", "--json"]).output)
    assert rows[0]["sha"] and rows[0]["modules"] == 6
    r = runner.invoke(app, ["code", "sync", "ghost"])
    assert r.exit_code == 1 and "no repository named" in r.output
    # --explain needs the code plugin (and only asks when code changed)
    r = runner.invoke(app, ["code", "sync", "--full", "--explain"])
    assert r.exit_code == 1 and "fathom plugins enable code" in r.output
    r = runner.invoke(app, ["code", "remove", "billing"])
    assert r.exit_code == 0 and not load_config(env.home).code.repos
    assert "[[billing-repo]]" not in (env.vault / "wiki/index.md").read_text()
    assert runner.invoke(app, ["code", "remove", "billing"]).exit_code == 1
    assert (env.vault / "wiki/code/billing/billing-repo.md").exists()


def test_explain_asks_the_code_analyst(fathom_env, repo):
    from fathom.core.plugins import enable

    env = fathom_env
    enable(env.home, "code")
    code.bind_repo(env.home, "billing", repo)
    r = runner.invoke(app, ["code", "sync", "--explain"])
    assert r.exit_code == 0, r.output
    sent = [m for batch in env.model.seen for m in batch]
    assert any(
        "code-analyst" in str(m.content) and "billing-repo.md" in str(m.content)
        for m in sent
    )


def test_scheduler_job(fathom_env, repo):
    from fathom.core.scheduler import build_scheduler, sync_jobs

    env = fathom_env
    code.bind_repo(env.home, "billing", repo)
    sched = build_scheduler(env.home, lambda name: None)
    sched.start(paused=True)
    try:
        assert sched.get_job(code.JOB_ID) is None
        cfg = env.home / "config.yaml"
        text = cfg.read_text().replace(
            "code:\n", "code:\n  schedule: '30 1 * * *'\n", 1
        )
        cfg.write_text(text)
        sync_jobs(sched, env.home, lambda name: None)
        assert sched.get_job(code.JOB_ID) is not None
    finally:
        sched.shutdown(wait=False)
    code.scheduled_sync(env.home)  # never raises
    assert code.load_state(env.home, "billing")["sha"]
    code.scheduled_sync(env.home / "missing")  # a broken home is logged, not raised


def test_the_plugin_and_its_agent(fathom_env):
    from fathom.core.plugins import enable
    from fathom.core.registry import discover_agents
    from fathom.core.settings import user_agents_dir

    env = fathom_env
    out = enable(env.home, "code")
    assert out["agents"] == ["code-analyst"] or "code-analyst" in str(out)
    r = discover_agents([user_agents_dir(env.home)])
    agent = next(a for a in r.agents if a.name == "code-analyst")
    assert "code" in agent.tools and "code-page" in agent.skills


def test_demo_has_a_repository(tmp_path, monkeypatch):
    from fathom.core.demo import DEMO_REPO, seed_demo

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("FATHOM_VAULT", raising=False)
    home = tmp_path / "home"
    seed_demo(home, tmp_path / "demo")
    cfg = load_config(home)
    assert cfg.code.repos[DEMO_REPO].platform == "tidepool"
    page = (tmp_path / "demo/wiki/code/tidepool/tidepool-repo.md").read_text()
    assert "Iceberg" in page and "TP-131" in page and "ADR-0002" in page
    assert not Vault(tmp_path / "demo").is_dirty()
    # a second demo leaves the bound repository alone
    r = seed_demo(home, tmp_path / "demo2")
    assert any("already bound" in n for n in r.notes)
