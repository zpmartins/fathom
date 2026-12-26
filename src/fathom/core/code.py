"""Repositories as sources (F-026): read a git repository, write its wiki pages.

A repository at a commit is treated like any raw source: immutable, read only.
Fathom reads it with plain ``git`` read commands (``rev-parse``, ``ls-tree``,
``cat-file``, ``log``), never checks anything out and never writes to it. The
code itself never enters the vault: pages hold paths, symbols, line numbers
and links at the commit.

Everything here is deterministic, with no model:

- the files and their languages;
- **modules**: the first folder that holds code, below container folders
  such as ``src/``, ``packages/`` or ``services/``;
- **symbols**: top-level classes and functions with their first doc line
  (Python by its syntax tree; JavaScript, TypeScript, Go, Java and Kotlin by
  declaration patterns);
- **imports** between modules (Python absolute and relative imports;
  JavaScript and TypeScript relative imports);
- **dependencies** from manifests (``pyproject.toml``, ``requirements.txt``,
  ``package.json``, ``go.mod``, ``pom.xml``, ``Cargo.toml``);
- **interfaces** (OpenAPI paths, ``.proto`` services, GraphQL types);
- **decisions** (ADRs in ``docs/adr``, ``docs/decisions`` or ``adr``);
- **owners** (``CODEOWNERS``) and **who works on it** and **churn** from
  ``git log`` (the last 180 days);
- **work items**: issue keys (``TP-12``) in commit subjects.

``sync`` writes ``wiki/code/<repo>/<repo>-repo.md`` (the repository) and one
``wiki/code/<repo>/<repo>-mod-<module>.md`` per module. Each has a generated
``code`` block that is rewritten; the rest of the page (``## What it does``,
which the ``code-analyst`` agent or the owner writes) is kept. Only modules
whose files changed since the last synced commit are rewritten. Every
extracted string goes through secret masking first.
"""

from __future__ import annotations

import ast
import hashlib
import json
import logging
import re
import subprocess
import tomllib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from fathom.core.blocks import replace_block
from fathom.core.text import split_page
from fathom.core.vault import Vault

log = logging.getLogger(__name__)

CODE_DIR = "wiki/code"
STATE_DIR = "code"  # in the Fathom home: <name>.json, the last synced commit
BLOCK = "code"
INDEX_BLOCK = "code-index"
JOB_ID = "fathom:code-sync"  # prefixed, as backup and digest: no routine clashes
MAX_FILE_BYTES = 200_000  # larger source files are listed, not read
MAX_READ_BYTES = 30_000_000  # all files read for one sync
MAX_MODULES = 80
MAX_SYMBOLS = 40  # per module page
HISTORY_DAYS = 180
CHURN_DAYS = 90
MAX_COMMITS = 2000
CONTAINERS = {
    "src",
    "lib",
    "libs",
    "packages",
    "apps",
    "services",
    "modules",
    "cmd",
    "internal",
    "pkg",
    "app",
    "main",
    "java",
    "kotlin",
    "python",
}
LANGUAGES = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".go": "Go",
    ".java": "Java",
    ".kt": "Kotlin",
    ".rs": "Rust",
    ".rb": "Ruby",
    ".cs": "C#",
    ".php": "PHP",
    ".scala": "Scala",
    ".swift": "Swift",
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".hpp": "C++",
    ".sql": "SQL",
    ".sh": "Shell",
    ".tf": "Terraform",
    ".proto": "Protocol Buffers",
    ".graphql": "GraphQL",
    ".gql": "GraphQL",
}
_SKIP_DIRS = {
    "node_modules",
    "vendor",
    "dist",
    "build",
    "target",
    ".venv",
    "venv",
    "__pycache__",
    ".git",
    "third_party",
    "coverage",
}
_TEST_DIRS = {"tests", "test", "__tests__", "spec", "e2e"}
_MANIFESTS = {
    "pyproject.toml",
    "requirements.txt",
    "package.json",
    "go.mod",
    "pom.xml",
    "Cargo.toml",
}
_ISSUE_RE = re.compile(r"\b([A-Z][A-Z0-9]{1,9}-\d{1,6})\b")
_ADR_DIRS = ("docs/adr/", "docs/adrs/", "docs/decisions/", "adr/", "doc/adr/")
_JS_SYMBOL_RE = re.compile(
    r"^export\s+(?:default\s+)?(?:async\s+)?"
    r"(?P<kind>function\*?|class|const|let|interface|type|enum)\s+(?P<name>[A-Za-z_$][\w$]*)",
    re.MULTILINE,
)
_GO_SYMBOL_RE = re.compile(
    r"^(?:func\s+(?:\([^)]*\)\s*)?(?P<func>[A-Z]\w*)|type\s+(?P<type>[A-Z]\w*)\s+(?P<kind>struct|interface))",
    re.MULTILINE,
)
_JAVA_SYMBOL_RE = re.compile(
    r"^\s*public\s+(?:final\s+|abstract\s+|sealed\s+|data\s+)*(?P<kind>class|interface|enum|record)\s+(?P<name>\w+)",
    re.MULTILINE,
)
_KT_SYMBOL_RE = re.compile(
    r"^(?:data\s+|sealed\s+|abstract\s+|open\s+)*(?P<kind>class|interface|object|fun)\s+(?P<name>[A-Za-z_]\w*)",
    re.MULTILINE,
)
_JS_IMPORT_RE = re.compile(
    r"""(?:import\s[^'"]*?from\s*|import\s*\(\s*|require\s*\(\s*)['"](?P<p>\.{1,2}/[^'"]+)['"]"""
)
_PROTO_RE = re.compile(r"^\s*service\s+(\w+)", re.MULTILINE)
_RPC_RE = re.compile(r"^\s*rpc\s+(\w+)", re.MULTILINE)
_GQL_RE = re.compile(r"^\s*type\s+(Query|Mutation|Subscription)\b", re.MULTILINE)


class CodeError(ValueError):
    pass


# -- reading the repository ----------------------------------------------------


def _git(path: Path, *args: str, stdin: bytes | None = None) -> bytes:
    """A read-only git command in ``path``. Hooks and fsmonitor are off."""
    cmd = [
        "git",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.quotePath=false",
        "--no-pager",
        "-C",
        str(path),
        *args,
    ]
    try:
        p = subprocess.run(cmd, input=stdin, capture_output=True, check=False)
    except OSError as e:
        raise CodeError(f"git is not available: {e}") from None
    if p.returncode != 0:
        msg = p.stderr.decode("utf-8", "replace").strip().splitlines()
        raise CodeError(msg[-1] if msg else f"git {args[0]} failed")
    return p.stdout


def resolve(path: Path, branch: str | None = None) -> str:
    """The commit ``branch`` (default HEAD) points at in the clone at ``path``."""
    if not Path(path).is_dir():
        raise CodeError(f"{path} is not a folder")
    ref = branch or "HEAD"
    if ref.startswith("-"):
        raise CodeError(f"invalid branch {ref!r}")
    try:
        out = _git(path, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    except CodeError:
        raise CodeError(f"{path}: no commit at {ref!r} (is it a git clone?)") from None
    return out.decode().strip()


def _tree(path: Path, sha: str) -> list[tuple[str, str, int]]:
    """(path, blob sha, size) of every file at ``sha``."""
    out = _git(path, "ls-tree", "-r", "-z", "--long", sha)
    files = []
    for entry in out.decode("utf-8", "replace").split("\0"):
        if not entry or "\t" not in entry:
            continue
        meta, name = entry.split("\t", 1)
        parts = meta.split()
        if len(parts) < 4 or parts[1] != "blob":
            continue
        size = int(parts[3]) if parts[3].isdigit() else 0
        files.append((name, parts[2], size))
    return files


def _read_blobs(path: Path, shas: list[str]) -> dict[str, bytes]:
    if not shas:
        return {}
    out = _git(
        path, "cat-file", "--batch", stdin="".join(f"{s}\n" for s in shas).encode()
    )
    blobs: dict[str, bytes] = {}
    pos = 0
    for sha in shas:
        nl = out.index(b"\n", pos)
        header = out[pos:nl].split()
        pos = nl + 1
        if len(header) < 3 or header[1] != b"blob":
            continue
        size = int(header[2])
        blobs[sha] = out[pos : pos + size]
        pos += size + 1
    return blobs


def _skipped(name: str) -> bool:
    parts = name.split("/")
    return any(
        p in _SKIP_DIRS or (p.startswith(".") and p != ".github") for p in parts[:-1]
    )


# -- modules -------------------------------------------------------------------


def group_modules(files: list[str]) -> dict[str, list[str]]:
    """Source files by module (a folder path; ``""`` is the root).

    A module is the first folder below container folders (``src/``,
    ``packages/``, ...) and below a package that is the only folder in its
    container (``src/fathom/core`` rather than ``src/fathom``); tests are one
    module per test folder. At most ``MAX_MODULES``: the deepest are folded
    into their parent.
    """
    code = [f for f in files if PurePosixPath(f).suffix in LANGUAGES]
    children: dict[str, set[str]] = defaultdict(set)
    for f in code:
        parts = f.split("/")[:-1]
        for i in range(1, len(parts)):
            children["/".join(parts[:i])].add(parts[i])
    out: dict[str, list[str]] = defaultdict(list)
    for f in code:
        parts = f.split("/")[:-1]
        if not parts:
            key = ""
        elif parts[0] in _TEST_DIRS:
            key = parts[0]
        else:
            i = 0
            while i < len(parts) - 1 and i < 3:
                parent = "/".join(parts[:i])
                lone = (
                    i > 0 and parts[i - 1] in CONTAINERS and len(children[parent]) == 1
                )
                nested = i + 1 < len(parts) and parts[i + 1] in CONTAINERS  # web/src
                if parts[i] in CONTAINERS or lone or nested:
                    i += 1
                    continue
                break
            key = "/".join(parts[: i + 1])
        out[key].append(f)
    while len(out) > MAX_MODULES:  # fold the deepest module into its parent
        deepest = max(out, key=lambda k: (k.count("/"), k))
        if "/" not in deepest:
            break
        out[deepest.rsplit("/", 1)[0]].extend(out.pop(deepest))
    return {k: sorted(v) for k, v in sorted(out.items())}


def module_slug(module: str) -> str:
    if not module:
        return "root"
    slug = re.sub(r"[^a-z0-9]+", "-", module.lower()).strip("-")
    return slug[:60] or "module"


def safe(text: str) -> str:
    """Text from a repository, made inert in a wiki page: no ``[[links]]``,
    no HTML comments (a generated block's markers), on one line."""
    text = " ".join(str(text).split())
    return text.replace("[[", "[ [").replace("]]", "] ]").replace("<!--", "&lt;!--")


# -- facts from file contents --------------------------------------------------


@dataclass
class Symbol:
    name: str
    kind: str
    file: str
    line: int
    doc: str = ""


def _first_line(doc: str | None) -> str:
    if not doc:
        return ""
    line = doc.strip().splitlines()[0].strip() if doc.strip() else ""
    return line[:160]


def python_facts(
    text: str, file: str
) -> tuple[list[Symbol], list[tuple[str, int]], str]:
    """Top-level symbols, imports (dotted name, level) and the module docstring."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return [], [], ""
    symbols: list[Symbol] = []
    imports: list[tuple[str, int]] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            if node.name.startswith("_"):
                continue
            kind = "class" if isinstance(node, ast.ClassDef) else "function"
            symbols.append(
                Symbol(
                    node.name,
                    kind,
                    file,
                    node.lineno,
                    _first_line(ast.get_docstring(node)),
                )
            )
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend((a.name, 0) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level and not base:
                imports.extend((a.name, node.level) for a in node.names)
            else:
                imports.append((base, node.level))
    return symbols, imports, _first_line(ast.get_docstring(tree))


def regex_symbols(text: str, file: str) -> list[Symbol]:
    suffix = PurePosixPath(file).suffix
    out: list[Symbol] = []

    def line_of(pos: int) -> int:
        return text.count("\n", 0, pos) + 1

    if suffix in (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"):
        for m in _JS_SYMBOL_RE.finditer(text):
            kind = m["kind"].rstrip("*")
            out.append(Symbol(m["name"], kind, file, line_of(m.start())))
    elif suffix == ".go":
        for m in _GO_SYMBOL_RE.finditer(text):
            name = m["func"] or m["type"]
            kind = "function" if m["func"] else m["kind"]
            out.append(Symbol(name, kind, file, line_of(m.start())))
    elif suffix == ".java":
        for m in _JAVA_SYMBOL_RE.finditer(text):
            out.append(Symbol(m["name"], m["kind"], file, line_of(m.start())))
    elif suffix == ".kt":
        for m in _KT_SYMBOL_RE.finditer(text):
            if not m["name"].startswith("_"):
                out.append(Symbol(m["name"], m["kind"], file, line_of(m.start())))
    return out


def _deps_pyproject(text: str) -> tuple[list[str], str, str]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return [], "", ""
    project = data.get("project") or {}
    deps = list(project.get("dependencies") or [])
    poetry = ((data.get("tool") or {}).get("poetry") or {}).get("dependencies") or {}
    deps += [k for k in poetry if k.lower() != "python"]
    names = [re.split(r"[\s<>=!~;\[(]", str(d), maxsplit=1)[0] for d in deps]
    return (
        [n for n in names if n],
        str(project.get("name") or ""),
        str(project.get("description") or ""),
    )


def manifest_facts(name: str, text: str) -> tuple[str, list[str], str, str]:
    """(ecosystem, dependency names, package name, description) from a manifest."""
    base = PurePosixPath(name).name
    if base == "pyproject.toml":
        deps, pkg, desc = _deps_pyproject(text)
        return "Python", deps, pkg, desc
    if base == "requirements.txt":
        deps = []
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if line and not line.startswith(("-", "git+", "http")):
                deps.append(re.split(r"[\s<>=!~;\[]", line, maxsplit=1)[0])
        return "Python", deps, "", ""
    if base == "package.json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return "JavaScript", [], "", ""
        if not isinstance(data, dict):
            return "JavaScript", [], "", ""
        deps = list((data.get("dependencies") or {}).keys())
        return (
            "JavaScript",
            deps,
            str(data.get("name") or ""),
            str(data.get("description") or ""),
        )
    if base == "go.mod":
        mod = re.search(r"^module\s+(\S+)", text, re.MULTILINE)
        deps = re.findall(
            r"^\s*([a-z0-9][\w.\-/]+\.[a-z]{2,}[\w.\-/]*)\s+v[\d.]", text, re.MULTILINE
        )
        return "Go", deps, mod[1] if mod else "", ""
    if base == "pom.xml":
        body = re.sub(r"<parent>.*?</parent>", "", text, flags=re.DOTALL)
        deps = re.findall(
            r"<dependency>.*?<artifactId>([^<]+)</artifactId>", body, re.DOTALL
        )
        art = re.search(r"<artifactId>([^<]+)</artifactId>", body)
        return "Java", deps, art[1] if art else "", ""
    if base == "Cargo.toml":
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            return "Rust", [], "", ""
        pkg = data.get("package") or {}
        return (
            "Rust",
            list((data.get("dependencies") or {}).keys()),
            str(pkg.get("name") or ""),
            str(pkg.get("description") or ""),
        )
    return "", [], "", ""


def openapi_facts(text: str) -> list[str]:
    """``METHOD /path`` for each operation of an OpenAPI or Swagger file."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return []
    if not isinstance(data, dict) or not ("openapi" in data or "swagger" in data):
        return []
    ops: list[str] = []
    for p, item in (data.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        for method in ("get", "post", "put", "patch", "delete"):
            if method in item:
                ops.append(f"{method.upper()} {p}")
    return ops


def adr_facts(text: str) -> tuple[str, str]:
    """(title, status) of an ADR in markdown."""
    title = ""
    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            break
    m = re.search(
        r"^[-*|\s]*(?:\*\*)?status(?::\*\*|\*\*)?\s*[:|]?\s*\**\s*([A-Za-z][\w -]*)",
        text,
        re.IGNORECASE | re.MULTILINE,
    ) or re.search(
        r"^##\s*status\s*\n+\s*([A-Za-z][\w -]*)", text, re.IGNORECASE | re.MULTILINE
    )
    return title, (m[1].strip().rstrip("|").strip() if m else "")


def readme_summary(text: str) -> str:
    """The first paragraph of prose in a README (no headings, badges or HTML)."""
    para: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            if para:
                break
            continue
        if s.startswith(("#", "[!", "![", "<", "```", "|", "---", "===")):
            if para:
                break
            continue
        para.append(s)
    return " ".join(para)[:400]


def codeowners(text: str) -> list[tuple[str, list[str]]]:
    rules = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) >= 2:
            rules.append((parts[0], parts[1:]))
    return rules


def owners_of(module: str, rules: list[tuple[str, list[str]]]) -> list[str]:
    """Owners of a module folder: the last CODEOWNERS rule that covers it wins."""
    found: list[str] = []
    target = f"/{module}/" if module else "/"
    for pattern, who in rules:
        pat = pattern if pattern.startswith("/") else f"/{pattern}"
        everything = pat in ("/*", "/")
        folder = pat.endswith("/") and target.startswith(pat)
        plain = (
            "*" not in pat and not pat.endswith("/") and target.startswith(pat + "/")
        )
        if everything or folder or plain:
            found = who
    return found


# -- history -------------------------------------------------------------------


@dataclass
class Commit:
    sha: str
    author: str
    day: date
    subject: str
    files: list[str]


def history(path: Path, sha: str, days: int = HISTORY_DAYS) -> list[Commit]:
    since = (date.today() - timedelta(days=days)).isoformat()
    out = _git(
        path,
        "log",
        f"--since={since}",
        f"--max-count={MAX_COMMITS}",
        "--no-merges",
        "--name-only",
        "-z",
        "--format=%x01%H%x09%an%x09%ad%x09%s",
        "--date=short",
        sha,
    ).decode("utf-8", "replace")
    commits: list[Commit] = []
    for chunk in out.split("\x01")[1:]:
        head, _, rest = chunk.partition("\n")
        parts = head.split("\t", 3)
        if len(parts) < 4:
            continue
        try:
            day = date.fromisoformat(parts[2])
        except ValueError:
            continue
        files = [f for f in rest.replace("\n", "\0").split("\0") if f.strip()]
        commits.append(Commit(parts[0], parts[1], day, parts[3], files))
    return commits


# -- the whole extraction ------------------------------------------------------


@dataclass
class Module:
    key: str  # folder path, "" for the root
    files: list[str]
    languages: dict[str, int] = field(default_factory=dict)
    symbols: list[Symbol] = field(default_factory=list)
    doc: str = ""
    imports: set[str] = field(default_factory=set)  # other module keys
    used_by: set[str] = field(default_factory=set)
    owners: list[str] = field(default_factory=list)
    authors: Counter = field(default_factory=Counter)
    commits: int = 0  # in the last CHURN_DAYS
    work_items: Counter = field(default_factory=Counter)
    fingerprint: str = ""
    lines: int = 0
    last_change: date | None = None


@dataclass
class RepoFacts:
    name: str
    sha: str
    files: int
    languages: dict[str, int]
    modules: dict[str, Module]
    dependencies: dict[str, list[str]]  # ecosystem -> names
    package: str
    summary: str
    interfaces: list[tuple[str, list[str]]]  # (file, operations)
    decisions: list[tuple[str, str, str]]  # (file, title, status)
    authors: Counter
    work_items: Counter
    last_commit: date | None
    tests: int  # test files
    stems: dict[str, str] = field(default_factory=dict)  # module -> page name
    commits: list[Commit] = field(default_factory=list)  # the read history
    file_lines: dict[str, int] = field(default_factory=dict)  # source files
    dep_specs: dict[str, dict[str, str]] = field(default_factory=dict)


def _python_module_index(files: list[str]) -> dict[str, str]:
    """Dotted Python module name -> file, for files under any folder."""
    index: dict[str, str] = {}
    for f in files:
        if not f.endswith(".py"):
            continue
        parts = f[:-3].split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        for start in range(len(parts)):  # src/fathom/core/x -> fathom.core.x too
            dotted = ".".join(parts[start:])
            if dotted:
                index.setdefault(dotted, f)
    return index


def _resolve_python(
    name: str, level: int, file: str, index: dict[str, str], files_set: set[str]
) -> str | None:
    if level:
        base = file.split("/")[:-1]
        if level > 1:
            base = base[: len(base) - (level - 1)]
        cand = "/".join(base + ([*name.split(".")] if name else []))
        for f in (f"{cand}.py", f"{cand}/__init__.py"):
            if f in files_set:
                return f
        return None
    parts = name.split(".")
    while parts:
        f = index.get(".".join(parts))
        if f:
            return f
        parts = parts[:-1]
    return None


def _resolve_js(target: str, file: str, files: set[str]) -> str | None:
    base = PurePosixPath(file).parent
    joined = PurePosixPath(*(base / target).parts)
    # normalise ../ by hand (PurePosixPath keeps them)
    parts: list[str] = []
    for p in joined.parts:
        if p == "..":
            if parts:
                parts.pop()
        elif p != ".":
            parts.append(p)
    stem = "/".join(parts)
    for cand in (
        stem,
        *(f"{stem}{e}" for e in (".ts", ".tsx", ".js", ".jsx", ".mjs")),
        *(f"{stem}/index{e}" for e in (".ts", ".tsx", ".js", ".jsx")),
    ):
        if cand in files:
            return cand
    return None


def extract(
    path: Path,
    name: str,
    sha: str,
    *,
    mask: Callable[[str], str] = lambda s: s,
) -> RepoFacts:
    """Everything Fathom knows about the repository at ``sha``, with no model."""
    from fathom.core.code_analysis import dependency_specs

    tree = [(f, b, s) for f, b, s in _tree(path, sha) if not _skipped(f)]
    names = [f for f, _, _ in tree]
    blob_of = {f: b for f, b, _ in tree}
    size_of = {f: s for f, _, s in tree}
    modules_files = group_modules(names)
    module_for = {f: m for m, fs in modules_files.items() for f in fs}

    def wanted(f: str) -> bool:
        base = PurePosixPath(f).name
        low = f.lower()
        return (
            PurePosixPath(f).suffix in LANGUAGES
            or base in _MANIFESTS
            or base == "CODEOWNERS"
            or base.lower() in ("readme.md", "readme.rst", "readme.txt", "readme")
            or (low.endswith((".md", ".markdown")) and low.startswith(_ADR_DIRS))
            or (
                low.endswith((".yaml", ".yml", ".json"))
                and ("openapi" in low or "swagger" in low)
            )
        )

    to_read: list[str] = []
    budget = MAX_READ_BYTES
    for f in names:
        if wanted(f) and size_of[f] <= MAX_FILE_BYTES and budget >= size_of[f]:
            to_read.append(f)
            budget -= size_of[f]
    reading = set(to_read)
    blobs = _read_blobs(path, sorted({blob_of[f] for f in to_read}))

    def text(f: str) -> str:
        return mask(blobs.get(blob_of[f], b"").decode("utf-8", "replace"))

    modules = {m: Module(m, fs) for m, fs in modules_files.items()}
    languages: Counter = Counter()
    deps: dict[str, list[str]] = defaultdict(list)
    specs: dict[str, dict[str, str]] = defaultdict(dict)
    file_lines: dict[str, int] = {}
    package = summary = ""
    interfaces: list[tuple[str, list[str]]] = []
    decisions: list[tuple[str, str, str]] = []
    owner_rules: list[tuple[str, list[str]]] = []
    py_index = _python_module_index(names)
    name_set = set(names)
    tests = 0
    for f in names:
        suffix = PurePosixPath(f).suffix
        base = PurePosixPath(f).name
        if (
            f.split("/")[0] in _TEST_DIRS
            or base.startswith("test_")
            or ".test." in base
            or ".spec." in base
        ):
            tests += suffix in LANGUAGES
        if suffix in LANGUAGES:
            languages[LANGUAGES[suffix]] += 1
            file_lines[f] = size_of[f] // 40  # an estimate until the file is read
        if f not in reading:
            continue
        body = text(f)
        if base in _MANIFESTS:
            eco, found, pkg, desc = manifest_facts(f, body)
            if eco:
                for k, v in dependency_specs(f, body).items():
                    specs[eco].setdefault(k, v)
                for d in found:
                    if safe(d) not in deps[eco]:
                        deps[eco].append(safe(d))
                if "/" not in f:
                    package = package or pkg
                    summary = summary or desc
            continue
        if base == "CODEOWNERS" and f in (
            "CODEOWNERS",
            ".github/CODEOWNERS",
            "docs/CODEOWNERS",
        ):
            owner_rules = codeowners(body)
            continue
        if base.lower().startswith("readme") and "/" not in f:
            summary = readme_summary(body) or summary
            continue
        low = f.lower()
        if low.startswith(_ADR_DIRS) and low.endswith((".md", ".markdown")):
            title, status = adr_facts(body)
            if title:
                decisions.append((f, safe(title), safe(status)))
            continue
        if low.endswith((".yaml", ".yml", ".json")):
            ops = openapi_facts(body)
            if ops:
                interfaces.append((f, [safe(o) for o in ops]))
            continue
        if suffix == ".proto":
            svc = _PROTO_RE.findall(body)
            if svc:
                interfaces.append(
                    (
                        f,
                        [f"service {s}" for s in svc]
                        + [f"rpc {r}" for r in _RPC_RE.findall(body)],
                    )
                )
        if suffix in (".graphql", ".gql") and _GQL_RE.search(body):
            interfaces.append((f, [f"type {t}" for t in _GQL_RE.findall(body)]))
        mod = modules.get(module_for.get(f, ""))
        if mod is None:
            continue
        file_lines[f] = body.count("\n") + 1
        mod.lines += file_lines[f]
        if suffix == ".py":
            syms, imps, doc = python_facts(body, f)
            doc = safe(doc)
            for sym in syms:
                sym.doc = safe(sym.doc)
            mod.symbols.extend(syms)
            if PurePosixPath(f).name == "__init__.py" and doc:
                mod.doc = mod.doc or doc
            elif doc and not mod.doc:
                mod.doc = doc
            for imp, level in imps:
                target = _resolve_python(imp, level, f, py_index, name_set)
                if target and module_for.get(target, mod.key) != mod.key:
                    mod.imports.add(module_for[target])
        else:
            mod.symbols.extend(regex_symbols(body, f))
            if suffix in (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"):
                for m in _JS_IMPORT_RE.finditer(body):
                    target = _resolve_js(m["p"], f, name_set)
                    if target and module_for.get(target, mod.key) != mod.key:
                        mod.imports.add(module_for[target])
    for mod in modules.values():
        for other in mod.imports:
            if other in modules:
                modules[other].used_by.add(mod.key)
        for f in mod.files:
            suffix = PurePosixPath(f).suffix
            mod.languages[LANGUAGES[suffix]] = (
                mod.languages.get(LANGUAGES[suffix], 0) + 1
            )
        mod.owners = [safe(o) for o in owners_of(mod.key, owner_rules)]
        mod.fingerprint = hashlib.sha1(
            "\n".join(f"{f} {blob_of[f]}" for f in mod.files).encode(),
            usedforsecurity=False,
        ).hexdigest()

    commits = history(path, sha)
    churn_since = date.today() - timedelta(days=CHURN_DAYS)
    authors: Counter = Counter()
    items: Counter = Counter()
    for c in commits:
        c.author = author = safe(mask(c.author))  # the analysis reads it too
        keys = _ISSUE_RE.findall(c.subject)
        authors[author] += 1
        items.update(keys)
        touched = {module_for[f] for f in c.files if f in module_for}
        for m in touched:
            mod = modules[m]
            mod.authors[author] += 1
            if mod.last_change is None or c.day > mod.last_change:
                mod.last_change = c.day
            mod.work_items.update(keys)
            if c.day >= churn_since:
                mod.commits += 1
    return RepoFacts(
        name=name,
        sha=sha,
        files=len(names),
        languages=dict(languages.most_common()),
        modules=modules,
        dependencies={k: sorted(set(v), key=str.casefold) for k, v in deps.items()},
        package=safe(package),
        summary=safe(summary),
        interfaces=interfaces,
        decisions=decisions,
        authors=authors,
        work_items=items,
        last_commit=commits[0].day if commits else None,
        tests=tests,
        stems=module_stems(name, modules),
        commits=commits,
        file_lines=file_lines,
        dep_specs={k: dict(sorted(v.items())) for k, v in specs.items()},
    )


# -- pages ---------------------------------------------------------------------


def repo_page_stem(name: str) -> str:
    return f"{name}-repo"


def module_page_stem(name: str, module: str) -> str:
    """``<repo>-mod-<slug>``: never the repository page's ``<repo>-repo``."""
    return f"{name}-mod-{module_slug(module)}"


def module_stems(name: str, keys: Iterable[str]) -> dict[str, str]:
    """A page name for each module; two folders that slug alike get -2, -3."""
    out: dict[str, str] = {}
    used: set[str] = set()
    for key in sorted(keys):
        stem = base = module_page_stem(name, key)
        n = 2
        while stem in used:
            stem = f"{base}-{n}"
            n += 1
        used.add(stem)
        out[key] = stem
    return out


def page_path(name: str, stem: str) -> str:
    return f"{CODE_DIR}/{name}/{stem}.md"


def file_url(url: str, sha: str, file: str, line: int | None = None) -> str:
    """Where ``file`` (at ``line``) is shown at commit ``sha`` on the code host.

    Bitbucket Cloud, Bitbucket Server or Data Center (``/projects/X/repos/y``),
    Azure DevOps and GitLab have their own shapes; anything else gets
    GitHub's (``/blob/<sha>/<file>#L<n>``), which Gitea and Forgejo share.
    """
    from urllib.parse import quote

    host = url.split("/")[2].lower() if "://" in url else ""
    f = quote(file)
    if host == "bitbucket.org" or host.endswith(".bitbucket.org"):
        return f"{url}/src/{sha}/{f}" + (f"#lines-{line}" if line else "")
    if "/projects/" in url and "/repos/" in url:
        return f"{url}/browse/{f}?at={sha}" + (f"#{line}" if line else "")
    if host == "dev.azure.com" or host.endswith(".visualstudio.com"):
        return f"{url}?path=/{f}&version=GC{sha}" + (
            f"&line={line}&lineEnd={line}&lineStartColumn=1" if line else ""
        )
    if "gitlab" in host:
        return f"{url}/-/blob/{sha}/{f}" + (f"#L{line}" if line else "")
    return f"{url}/blob/{sha}/{f}" + (f"#L{line}" if line else "")


def _link(url: str | None, sha: str, file: str, line: int | None = None) -> str:
    """A link to ``file`` at the commit, or the path in code when there is no url."""
    shown = safe(file)
    if not url:
        return f"`{shown}`" + (f" (line {line})" if line else "")
    return f"[`{shown}`]({file_url(url, sha, file, line)})"


def _mermaid_id(key: str) -> str:
    return "m_" + (re.sub(r"[^A-Za-z0-9]", "_", key) or "root")


def _module_label(key: str) -> str:
    return key or "(root)"


def render_repo_block(facts: RepoFacts, url: str | None, platform: str | None) -> str:
    f = facts
    out: list[str] = [
        f"Read from commit `{f.sha[:12]}`"
        + (f" (last change {f.last_commit.isoformat()})" if f.last_commit else "")
        + f": {f.files} files, {sum(len(m.files) for m in f.modules.values())} source files"
        + f" in {len(f.modules)} modules, {f.tests} test files.",
        "",
    ]
    if platform:
        out += [f"Platform: [[{platform}]]", ""]
    out += [f"Analysis: [[{f.name}-analysis]]", ""]
    if f.languages:
        out += [
            "**Languages:** "
            + ", ".join(f"{lang} ({n})" for lang, n in f.languages.items()),
            "",
        ]
    out += [
        "### Modules",
        "",
        "| Module | Files | Changes (90 days) | Owners |",
        "|---|---|---|---|",
    ]
    for key, m in f.modules.items():
        stem = f.stems[key]  # no [[a|b]] alias: its pipe would split the cell
        owners = ", ".join(m.owners) or "–"
        out.append(f"| [[{stem}]] | {len(m.files)} | {m.commits} | {owners} |")
    edges = [(a, b) for a, m in f.modules.items() for b in sorted(m.imports)]
    if edges:
        out += [
            "",
            "### How the modules depend on each other",
            "",
            "```mermaid",
            "flowchart LR",
        ]
        for key in f.modules:
            out.append(f'  {_mermaid_id(key)}["{_module_label(key)}"]')
        for a, b in edges[:200]:
            out.append(f"  {_mermaid_id(a)} --> {_mermaid_id(b)}")
        out.append("```")
    if f.dependencies:
        out += ["", "### Dependencies", ""]
        for eco, names in sorted(f.dependencies.items()):
            shown = ", ".join(names[:60]) + (
                f" and {len(names) - 60} more" if len(names) > 60 else ""
            )
            out.append(f"- {eco}: {shown}")
    if f.interfaces:
        out += ["", "### Interfaces", ""]
        for file, ops in f.interfaces:
            more = f" and {len(ops) - 25} more" if len(ops) > 25 else ""
            out.append(
                f"- {_link(url, f.sha, file)}: "
                + ", ".join(f"`{o}`" for o in ops[:25])
                + more
            )
    if f.decisions:
        out += ["", "### Decisions in the repository", ""]
        for file, title, status in f.decisions:
            out.append(
                f"- {_link(url, f.sha, file)}: {title}"
                + (f" ({status})" if status else "")
            )
    if f.authors:
        out += [
            "",
            f"### Who works on it (last {HISTORY_DAYS} days)",
            "",
            ", ".join(f"{a} ({n})" for a, n in f.authors.most_common(10)),
        ]
    if f.work_items:
        out += [
            "",
            "### Work items in commit messages",
            "",
            ", ".join(f"{k} ({n})" for k, n in f.work_items.most_common(30)),
        ]
    return "\n".join(out)


def render_module_block(facts: RepoFacts, m: Module, url: str | None) -> str:
    f = facts
    out = [
        f"Module `{_module_label(m.key)}` of [[{repo_page_stem(f.name)}]] at commit `{f.sha[:12]}`:"
        f" {len(m.files)} files, about {m.lines} lines"
        + (
            " (" + ", ".join(f"{lang} {n}" for lang, n in m.languages.items()) + ")"
            if m.languages
            else ""
        )
        + ".",
        "",
    ]
    if m.owners:
        out += [f"**Owners (CODEOWNERS):** {', '.join(m.owners)}", ""]
    if m.symbols:
        out += ["### Key symbols", ""]
        for s in m.symbols[:MAX_SYMBOLS]:
            doc = f": {s.doc}" if s.doc else ""
            out.append(
                f"- `{s.name}` ({s.kind}) in {_link(url, f.sha, s.file, s.line)}{doc}"
            )
        if len(m.symbols) > MAX_SYMBOLS:
            out.append(f"- and {len(m.symbols) - MAX_SYMBOLS} more")
        out.append("")
    if m.imports:
        out.append(
            "**Uses:** "
            + ", ".join(
                f"[[{f.stems[k]}|{_module_label(k)}]]" for k in sorted(m.imports)
            )
        )
    if m.used_by:
        out.append(
            "**Used by:** "
            + ", ".join(
                f"[[{f.stems[k]}|{_module_label(k)}]]" for k in sorted(m.used_by)
            )
        )
    if m.imports or m.used_by:
        out.append("")
    out.append(f"**Changes in the last {CHURN_DAYS} days:** {m.commits}")
    if m.authors:
        out.append(
            "**Who works on it:** "
            + ", ".join(f"{a} ({n})" for a, n in m.authors.most_common(5))
        )
    if m.work_items:
        out.append(
            "**Work items:** " + ", ".join(k for k, _ in m.work_items.most_common(15))
        )
    out += ["", "### Files", ""]
    out += [f"- {_link(url, f.sha, file)}" for file in m.files[:60]]
    if len(m.files) > 60:
        out.append(f"- and {len(m.files) - 60} more")
    return "\n".join(out)


def _frontmatter(fields: dict[str, Any]) -> str:
    return (
        "---\n" + yaml.safe_dump(fields, sort_keys=False, allow_unicode=True) + "---\n"
    )


def _write_page(
    root: Path,
    rel: str,
    fields: dict[str, Any],
    title: str,
    intro: str,
    block: str,
    *,
    block_name: str = BLOCK,
    intro_heading: str = "What it does",
    block_heading: str = "From the code",
    dry_run: bool = False,
) -> bool:
    """Create the page, or update its frontmatter fields and generated block.

    The owner's (or the agent's) text outside the block is kept. Returns True
    when the file changed (with ``dry_run``, when it would change).
    """
    path = root / rel
    if path.exists():
        old = path.read_text(encoding="utf-8")
        fm, body = split_page(old)
        fm = {**fm, **fields}
        try:
            body = replace_block(body, block_name, block, heading=f"## {block_heading}")
        except ValueError as e:
            raise CodeError(f"{rel}: {e}") from None
        new = _frontmatter(fm) + body
    else:
        new = (
            _frontmatter(fields)
            + f"# {title}\n\n## {intro_heading}\n\n{intro}\n\n## {block_heading}\n\n"
            + f"<!-- {block_name}:start -->\n{block}\n<!-- {block_name}:end -->\n"
        )
        old = None
    if new == old or dry_run:
        return new != old
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8")
    return True


# -- state and sync ------------------------------------------------------------


def _state_path(home: Path, name: str) -> Path:
    return Path(home) / STATE_DIR / f"{name}.json"


def load_state(home: Path, name: str) -> dict[str, Any]:
    p = _state_path(home, name)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_state(home: Path, name: str, state: dict[str, Any]) -> None:
    p = _state_path(home, name)
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    tmp.replace(p)


@dataclass
class SyncResult:
    name: str
    sha: str
    previous: str | None
    written: list[str]  # vault-relative pages created or changed
    removed: list[str]  # modules gone from the repository (pages kept, marked)
    modules: int
    commit: str | None = None  # the vault commit
    unchanged: bool = False
    explain: list[str] = field(default_factory=list)  # pages whose code changed
    analysis: bool = False  # the analysis page was rewritten

    def as_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "sha": self.sha,
            "previous": self.previous,
            "written": self.written,
            "removed": self.removed,
            "modules": self.modules,
            "commit": self.commit,
            "unchanged": self.unchanged,
            "explain": self.explain,
            "analysis": self.analysis,
        }


def _index_block(cfg_repos: dict[str, Any]) -> str:
    lines = []
    for name, rc in sorted(cfg_repos.items()):
        plat = f" (platform [[{rc.platform}]])" if rc.platform else ""
        lines.append(f"- [[{repo_page_stem(name)}]]: repository {name}{plat}")
    return "\n".join(lines) or "- (no repositories)"


def _binding(rc: Any) -> dict[str, Any]:
    """What of a repository's settings shows on its pages."""
    return {"platform": rc.platform, "url": rc.url, "branch": rc.branch}


def _write_index(root: Path, repos: dict[str, Any]) -> bool:
    """Rewrite the ``code-index`` block of ``wiki/index.md``; True if it changed."""
    index = root / "wiki" / "index.md"
    if not index.exists():
        return False
    old = index.read_text(encoding="utf-8")
    try:
        new = replace_block(old, INDEX_BLOCK, _index_block(repos), heading="## Code")
    except ValueError as e:
        raise CodeError(f"wiki/index.md: {e}") from None
    if new == old:
        return False
    index.write_text(new, encoding="utf-8")
    return True


def refresh_index(vault: Vault, repos: dict[str, Any]) -> str | None:
    """List ``repos`` in the index (after one is removed); commits if it changed."""
    with vault.lock():
        vault.commit_owner_edits()
        if _write_index(vault.root, repos):
            return vault.commit("code: index of repositories")
    return None


def _restore(vault: Vault, paths: Iterable[str]) -> None:
    """Undo a sync that failed half way: put back each page it touched."""
    for rel in paths:
        try:
            vault._run("checkout", "HEAD", "--", rel)
        except Exception:  # noqa: BLE001 - not tracked yet: a page this sync created
            (vault.root / rel).unlink(missing_ok=True)


def sync_repo(
    home: Path,
    vault: Vault,
    name: str,
    rc: Any,
    *,
    all_repos: dict[str, Any] | None = None,
    full: bool = False,
    mask: Callable[[str], str] = lambda s: s,
    today: date | None = None,
) -> SyncResult:
    """Read the repository and write its pages; commit them as one vault change.

    A failure part way leaves the vault as it was.
    """
    from fathom.core import code_analysis as ca

    today = today or date.today()
    all_repos = all_repos or {name: rc}
    sha = resolve(rc.path, rc.branch)
    state = load_state(home, name)
    previous = state.get("sha")
    known: dict[str, str] = dict(state.get("modules") or {})
    old_stems: dict[str, str] = dict(state.get("stems") or {})
    facts = extract(rc.path, name, sha, mask=mask)
    platform = (rc.platform or "").strip() or None
    root = vault.root
    repo_rel = page_path(name, repo_page_stem(name))
    unchanged = (
        previous == sha
        and not full
        and (root / repo_rel).exists()
        and known == {k: m.fingerprint for k, m in facts.modules.items()}
        and state.get("binding") == _binding(rc)
        and (state.get("analysis") or {}).get("version") == ca.SNAPSHOT_VERSION
    )
    if unchanged:  # the code is the same, but the wiki it is read against moves
        _, commit = ca.analyse_repo(home, vault, name, rc, all_repos, today=today)
        return SyncResult(
            name,
            sha,
            previous,
            [],
            [],
            len(facts.modules),
            commit,
            unchanged=True,
            analysis=commit is not None,
        )
    snap = ca.snapshot(facts)
    written: list[str] = []
    removed: list[str] = []
    explain: list[str] = []
    touched: list[str] = []
    new_known: dict[str, str] = {}
    with vault.lock():
        vault.commit_owner_edits()
        try:
            repo_fields: dict[str, Any] = {
                "type": "repository",
                "title": f"{name} (repository)",
                "repository": name,
                "commit": sha,
                "synced": today.isoformat(),
                "updated": today.isoformat(),
            }
            if facts.last_commit:
                repo_fields["committed"] = facts.last_commit.isoformat()
            if platform:
                repo_fields["platforms"] = [f"[[{platform}]]"]
            if rc.url:
                repo_fields["url"] = rc.url
            intro = (
                facts.summary
                or "(Not described yet: the code-analyst agent or you write this.)"
            )
            repo_new = not (root / repo_rel).exists()
            touched.append(repo_rel)
            if _write_page(
                root,
                repo_rel,
                repo_fields,
                f"{name} (repository)",
                intro,
                render_repo_block(facts, rc.url, platform),
            ):
                written.append(repo_rel)
            if repo_new or full or previous != sha:
                explain.append(repo_rel)
            for key, m in facts.modules.items():
                new_known[key] = m.fingerprint
                rel = page_path(name, facts.stems[key])
                # every block is rewritten (who uses a module can change without
                # its own files changing); only modules whose files changed are
                # given to the agent to explain again
                if full or known.get(key) != m.fingerprint or not (root / rel).exists():
                    explain.append(rel)
                fields: dict[str, Any] = {
                    "type": "module",
                    "title": f"{name}: {_module_label(key)}",
                    "repository": f"[[{repo_page_stem(name)}]]",
                    "path": key or ".",
                    "commit": sha,
                    "synced": today.isoformat(),
                    "updated": today.isoformat(),
                    "status": "active",
                }
                if m.last_change:
                    fields["committed"] = m.last_change.isoformat()
                if platform:
                    fields["platforms"] = [f"[[{platform}]]"]
                touched.append(rel)
                if _write_page(
                    root,
                    rel,
                    fields,
                    f"{name}: {_module_label(key)}",
                    m.doc or "(Not described yet.)",
                    render_module_block(facts, m, rc.url),
                ):
                    written.append(rel)
            for key in sorted(set(known) - set(facts.modules)):
                stem = old_stems.get(key) or module_page_stem(name, key)
                rel = page_path(name, stem)
                path = root / rel
                if not path.exists() or rel in touched:
                    continue
                fm, body = split_page(path.read_text(encoding="utf-8"))
                if fm.get("status") == "removed":
                    continue
                fm.update(
                    {"status": "removed", "commit": sha, "updated": today.isoformat()}
                )
                try:
                    body = replace_block(
                        body,
                        BLOCK,
                        f"No longer in the repository at commit `{sha[:12]}`.",
                        heading="## From the code",
                    )
                except ValueError as e:
                    raise CodeError(f"{rel}: {e}") from None
                touched.append(rel)
                path.write_text(_frontmatter(fm) + body, encoding="utf-8")
                removed.append(rel)
            touched += ["wiki/index.md", "wiki/log.md"]
            _write_index(root, all_repos)
            rel = page_path(name, ca.analysis_stem(name))
            touched.append(rel)
            _, analysed = ca.write_analysis(
                home, root, name, rc, all_repos, snap, today, stems=facts.stems
            )
            if analysed:
                written.append(rel)
                explain.append(rel)
            changed = [*written, *removed]
            if changed:
                body = "\n".join(f"- [[{PurePosixPath(p).stem}]]" for p in changed[:40])
                if len(changed) > 40:
                    body += f"\n- and {len(changed) - 40} more"
                vault.append_log(
                    "code-sync",
                    f"{name} at {sha[:12]}"
                    + (
                        f" (from {previous[:12]})"
                        if previous and previous != sha
                        else ""
                    ),
                    body,
                    today=today,
                )
            commit = vault.commit(f"code: {name} at {sha[:12]}") if changed else None
        except BaseException:
            _restore(vault, touched)
            raise
    _save_state(
        home,
        name,
        {
            "sha": sha,
            "modules": new_known,
            "stems": facts.stems,
            "binding": _binding(rc),
            "synced": datetime.now().isoformat(timespec="seconds"),
            "analysis": snap,
        },
    )
    return SyncResult(
        name,
        sha,
        previous,
        written,
        removed,
        len(facts.modules),
        commit,
        explain=explain,
        analysis=page_path(name, ca.analysis_stem(name)) in written,
    )


def sync_all(
    home: Path,
    cfg: Any,
    names: Iterable[str] | None = None,
    *,
    full: bool = False,
    mask: Callable[[str], str] = lambda s: s,
) -> list[tuple[str, SyncResult | str]]:
    """Sync the repositories named (default all); an error is reported per
    repository and never stops the others."""
    repos = cfg.code.repos
    wanted = list(names) if names else sorted(repos)
    out: list[tuple[str, SyncResult | str]] = []
    vault = Vault(cfg.vault)
    for name in wanted:
        rc = repos.get(name)
        if rc is None:
            out.append((name, f"no repository named {name!r}"))
            continue
        try:
            res = sync_repo(
                home, vault, name, rc, all_repos=repos, full=full, mask=mask
            )
        except CodeError as e:
            out.append((name, str(e)))
        except Exception as e:  # one repository must not stop the rest
            log.exception("code sync of %s failed", name)
            out.append((name, f"failed: {type(e).__name__}: {e}"))
        else:
            out.append((name, res))
    return out


def status(home: Path, cfg: Any) -> list[dict[str, Any]]:
    """Each bound repository with its platform and last synced commit."""
    rows = []
    for name, rc in sorted(cfg.code.repos.items()):
        st = load_state(home, name)
        rows.append(
            {
                "name": name,
                "path": str(rc.path),
                "platform": rc.platform,
                "branch": rc.branch,
                "url": rc.url,
                "sha": st.get("sha"),
                "synced": st.get("synced"),
                "modules": len(st.get("modules") or {}),
                "page": repo_page_stem(name),
            }
        )
    return rows


def masker(home: Path) -> Callable[[str], str]:
    from fathom.core.redaction import redactor_for, secret_values

    walk = redactor_for(secret_values(Path(home)))
    return lambda s: walk(s)


def bind_repo(
    home: Path,
    name: str,
    path: Path,
    platform: str | None = None,
    branch: str | None = None,
    url: str | None = None,
) -> str:
    """Bind the clone at ``path`` as repository ``name`` in ``config.yaml``.

    Checks that it is a git clone with a commit first; returns that commit.
    """
    from fathom.core.settings import _mapping, edit_config

    path = Path(path).expanduser().resolve()
    sha = resolve(path, branch)

    def change(data: Any) -> None:
        repos = _mapping(_mapping(data, "code"), "repos")
        entry: dict[str, Any] = {"path": str(path)}
        if platform:
            entry["platform"] = platform
        if branch:
            entry["branch"] = branch
        if url:
            entry["url"] = url
        repos[name] = entry

    edit_config(Path(home), change)
    return sha


def unbind_repo(home: Path, name: str) -> bool:
    """Take repository ``name`` out of ``config.yaml``; its pages stay."""
    from fathom.core.settings import _mapping, edit_config

    found = False

    def change(data: Any) -> None:
        nonlocal found
        repos = _mapping(_mapping(data, "code"), "repos")
        if name in repos:
            del repos[name]
            found = True

    edit_config(Path(home), change)
    _state_path(home, name).unlink(missing_ok=True)
    return found


MAX_READ_LINES = 400
_SECRET_NAMES = re.compile(
    r"(^|/)(\.env(\..*)?|\.npmrc|\.pypirc|\.netrc|\.git-credentials|id_(rsa|dsa|ecdsa|ed25519)"
    r"(\.pub)?|.*\.(pem|key|p12|pfx|jks|keystore|kdbx|tfstate|tfvars)"
    r"|.*(secret|credential|password|passwd|token)s?[^/]*)$",
    re.IGNORECASE,
)


def _secret_file(file: str) -> bool:
    """Dotfiles, files in dot-folders and names that usually hold secrets."""
    parts = file.split("/")
    hidden = any(p.startswith(".") and p not in (".github", ".gitlab") for p in parts)
    return hidden or bool(_SECRET_NAMES.search(file))


def read_at(
    path: Path,
    sha: str,
    file: str,
    start: int = 1,
    end: int = 200,
    mask: Callable[[str], str] = lambda s: s,
) -> str:
    """Lines ``start``..``end`` of ``file`` at commit ``sha``, numbered.

    Read from git's object store, never the working tree, so only files in
    the repository at that commit can be read. Dotfiles, files in dot-folders
    and files named like secrets (``.env``, ``*.pem``, ``*secret*``, ...) are
    refused. Fathom's own secret values are masked; other secrets committed
    in the file are not known to Fathom, hence the refusal above.
    """
    file = file.strip().lstrip("/")
    if not file or ".." in PurePosixPath(file).parts or file.startswith("-"):
        raise CodeError(f"invalid path {file!r}")
    if _secret_file(file):
        raise CodeError(
            f"{file} looks like a file of secrets or settings; it is not read"
        )
    try:
        size = int(_git(path, "cat-file", "-s", f"{sha}:{file}").decode().strip())
    except (CodeError, ValueError):
        raise CodeError(f"{file} is not in the repository at {sha[:12]}") from None
    if size > MAX_FILE_BYTES * 5:
        raise CodeError(f"{file} is too large to read ({size} bytes)")
    data = _git(path, "cat-file", "blob", f"{sha}:{file}")
    if b"\0" in data[:8000]:
        raise CodeError(f"{file} is a binary file")
    lines = mask(data.decode("utf-8", "replace")).splitlines()
    start = max(1, start)
    end = min(len(lines), max(start, end), start + MAX_READ_LINES - 1)
    width = len(str(end))
    body = "\n".join(f"{n:>{width}}  {lines[n - 1]}" for n in range(start, end + 1))
    more = f"\n(… {len(lines) - end} more lines)" if end < len(lines) else ""
    return f"{file} at {sha[:12]}, lines {start}-{end} of {len(lines)}:\n{body}{more}"


# -- schedule ------------------------------------------------------------------


def wanted_schedule(cfg: Any) -> str | None:
    cc = getattr(cfg, "code", None)
    if cc is None or not cc.repos or not cc.schedule:
        return None
    return cc.schedule


def scheduled_sync(home: Path) -> None:
    """What ``fathom serve`` runs on ``code.schedule``: sync every repository."""
    from fathom.core.config import load_config

    try:
        cfg = load_config(home)
        for name, res in sync_all(home, cfg, mask=masker(home)):
            if isinstance(res, str):
                log.warning("code sync of %s failed: %s", name, res)
    except Exception as e:  # noqa: BLE001 - a schedule must not crash serve
        log.warning("code sync failed: %s", e)


def explain_prompt(result: SyncResult) -> str:
    """The request to the code-analyst agent after a sync that changed pages."""
    pages = "\n".join(f"- /vault/{p}" for p in result.explain)
    name_analysis = f"{result.name}-analysis.md"
    return (
        f"Repository {result.name} was read at commit {result.sha[:12]}. "
        "These pages are new or changed:\n"
        f"{pages}\n\n"
        "Follow the code-page skill: for each page, read its `## From the code` "
        "block and write or update `## What it does` (a few sentences on its "
        "purpose and how it fits, from the facts there; never invent). Do not "
        "edit the generated block. For the analysis page "
        f"(`{name_analysis}`), write `## Reading it` instead: the few findings "
        "under `## Findings` that matter most and why, citing the module pages. "
        "Then report the pages you changed."
    )
