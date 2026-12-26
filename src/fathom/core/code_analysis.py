"""Functional and technical analysis of a bound repository (F-027).

Built on what ``fathom code sync`` reads (F-026), with no model:

**Technical** (from the code and its git history, saved at each sync):

- *hotspots*: churn times size per file, the usual first look at debt;
- *knowledge risk*: modules where one person made almost every change
  (the bus factor: how few people made more than half of the changes);
- *test presence*: code modules that no test imports and that hold no tests;
- *cycles*: modules that import each other, directly or round a loop;
- *dependencies* with their version specs, compared across repositories.

**Functional** (the code against the wiki, worked out when the page is
written, so new notes count without a new commit):

- *specification against implementation*: work items named in the
  platform's pages that no commit mentions; commits with no work item;
  API operations no page of the platform documents;
- *delivery trace*: each work item to the commits and modules it changed,
  and the wiki pages that name it;
- *architecture drift*: technologies the platform page lists that the code
  does not use, and code dependencies on another bound repository whose
  platform the map (``connects_to``) does not link.

The result is ``wiki/code/<repo>/<repo>-analysis.md`` (``type: code-analysis``)
with a generated ``code-analysis`` block; the owner's or the agent's reading
of it under ``## Reading it`` is kept.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from fathom.core import code as _code
from fathom.core.text import fold, link_name, split_page, wikilinks
from fathom.core.vault import Vault

BLOCK = "code-analysis"
SNAPSHOT_VERSION = 1
MAX_HOTSPOTS = 10
MIN_HOTSPOT_CHANGES = 2  # a file changed once is not a hotspot
MAX_TRACE = 30
MAX_LIST = 25
RISK_SHARE = 0.75
MIN_RISK_CHANGES = 2  # a module changed once says little about who knows it
_NOT_READ = {
    "wiki/index.md",
    "wiki/log.md",
}  # lists of pages, not statements  # a module where one person made this share of changes
_PARAM_RE = re.compile(r"\{[^}/\s]*\}|(?<=/):[A-Za-z_]\w*")
_SPEC_SPLIT = re.compile(r"[\s<>=!~;\[(]")


def analysis_stem(name: str) -> str:
    return f"{name}-analysis"


# -- dependency versions -------------------------------------------------------


def dependency_specs(file: str, text: str) -> dict[str, str]:
    """``{name: version spec}`` from a manifest ("" when no version is given)."""
    base = PurePosixPath(file).name
    out: dict[str, str] = {}

    def pep508(items: list[str]) -> None:
        for d in items:
            d = str(d).split(";", 1)[0].strip()
            name = _SPEC_SPLIT.split(d, maxsplit=1)[0]
            if not name:
                continue
            rest = d[len(name) :].strip()
            rest = re.sub(r"^\[[^\]]*\]", "", rest).strip()
            out[name] = rest

    if base == "pyproject.toml":
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            return {}
        pep508(list((data.get("project") or {}).get("dependencies") or []))
        poetry = ((data.get("tool") or {}).get("poetry") or {}).get("dependencies")
        for k, v in (poetry or {}).items():
            if k.lower() != "python":
                out[k] = _version(v)
    elif base == "requirements.txt":
        pep508(
            [
                line.split("#", 1)[0].strip()
                for line in text.splitlines()
                if line.strip() and not line.strip().startswith(("-", "git+", "http"))
            ]
        )
    elif base == "package.json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return {}
        if isinstance(data, dict):
            for k, v in (data.get("dependencies") or {}).items():
                out[k] = str(v)
    elif base == "go.mod":
        for m in re.finditer(
            r"^\s*(?:require\s+)?([a-z0-9][\w.\-/]+\.[a-z]{2,}[\w.\-/]*)\s+(v[\w.\-+]+)",
            text,
            re.MULTILINE,
        ):
            out[m[1]] = m[2]
    elif base == "Cargo.toml":
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            return {}
        for k, v in (data.get("dependencies") or {}).items():
            out[k] = _version(v)
    elif base == "pom.xml":
        body = re.sub(r"<parent>.*?</parent>", "", text, flags=re.DOTALL)
        for m in re.finditer(r"<dependency>(.*?)</dependency>", body, re.DOTALL):
            art = re.search(r"<artifactId>([^<]+)</artifactId>", m[1])
            ver = re.search(r"<version>([^<]+)</version>", m[1])
            if art:
                out[art[1]] = ver[1] if ver else ""
    return {_code.safe(k): _code.safe(v) for k, v in out.items()}


def _version(v: Any) -> str:
    if isinstance(v, str):
        return v
    return str(v.get("version", "")) if isinstance(v, dict) else ""


def _dep_key(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.lower())


# -- technical snapshot (saved at each sync) ----------------------------------


def _is_test_module(key: str, files: list[str]) -> bool:
    if key.split("/")[0] in _code._TEST_DIRS:
        return True
    return bool(files) and all(_is_test_file(f) for f in files)


def _is_test_file(f: str) -> bool:
    base = PurePosixPath(f).name
    return (
        f.split("/")[0] in _code._TEST_DIRS
        or "/tests/" in f"/{f}"
        or base.startswith("test_")
        or base.endswith(("_test.py", "_test.go", "Test.java", "Tests.java", "Test.kt"))
        or ".test." in base
        or ".spec." in base
    )


def bus_factor(authors: Counter) -> int:
    """How few people made more than half of the changes."""
    total = sum(authors.values())
    if not total:
        return 0
    done = 0
    for i, (_, n) in enumerate(authors.most_common(), 1):
        done += n
        if done * 2 > total:
            return i
    return len(authors)


def cycles(imports: dict[str, set[str]]) -> list[list[str]]:
    """Groups of modules that import each other (strongly connected, size > 1)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on: set[str] = set()
    out: list[list[str]] = []
    counter = 0

    def visit(v: str) -> None:  # iterative Tarjan would be overkill at 80 modules
        nonlocal counter
        index[v] = low[v] = counter
        counter += 1
        stack.append(v)
        on.add(v)
        for w in sorted(imports.get(v, ())):
            if w not in imports:
                continue
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            group = []
            while True:
                w = stack.pop()
                on.discard(w)
                group.append(w)
                if w == v:
                    break
            if len(group) > 1:
                out.append(sorted(group))

    for v in sorted(imports):
        if v not in index:
            visit(v)
    return sorted(out)


def snapshot(facts: _code.RepoFacts) -> dict[str, Any]:
    """What the analysis needs from one sync, as plain JSON."""
    module_for = {f: k for k, m in facts.modules.items() for f in m.files}
    since = date.today() - timedelta(days=_code.HISTORY_DAYS)
    churn: Counter = Counter()
    file_authors: dict[str, Counter] = defaultdict(Counter)
    work: dict[str, dict[str, Any]] = {}
    keyless_total = 0
    keyless_modules: Counter = Counter()
    for c in facts.commits:
        if c.day < since:
            continue
        keys = sorted(set(_code._ISSUE_RE.findall(c.subject)))
        touched = sorted({module_for[f] for f in c.files if f in module_for})
        for f in c.files:
            if f in module_for:
                churn[f] += 1
                file_authors[f][c.author] += 1
        if not keys:
            keyless_total += 1
            keyless_modules.update(touched)
        for k in keys:
            w = work.setdefault(
                k, {"commits": 0, "modules": [], "first": None, "last": None}
            )
            w["commits"] += 1
            w["modules"] = sorted(set(w["modules"]) | set(touched))
            day = c.day.isoformat()
            w["first"] = min(w["first"] or day, day)
            w["last"] = max(w["last"] or day, day)
    hotspots = []
    for f, n in churn.items():
        if (
            n < MIN_HOTSPOT_CHANGES
            or PurePosixPath(f).suffix not in _code.LANGUAGES
            or _is_test_file(f)
        ):
            continue
        lines = facts.file_lines.get(f, 0)
        hotspots.append(
            {
                "file": f,
                "module": module_for[f],
                "commits": n,
                "lines": lines,
                "score": n * max(lines, 1),
                "authors": len(file_authors[f]),
            }
        )
    hotspots.sort(key=lambda h: (-h["score"], -h["commits"], h["file"]))
    test_modules = {k for k, m in facts.modules.items() if _is_test_module(k, m.files)}
    tested: set[str] = set()
    for k in test_modules:
        tested |= facts.modules[k].imports
    for k, m in facts.modules.items():
        if any(_is_test_file(f) for f in m.files):
            tested.add(k)
    knowledge = []
    for k, m in facts.modules.items():
        if k in test_modules or not m.authors:
            continue
        total = sum(m.authors.values())
        top, n = m.authors.most_common(1)[0]
        knowledge.append(
            {
                "module": k,
                "commits": total,
                "authors": len(m.authors),
                "bus_factor": bus_factor(m.authors),
                "top": top,
                "share": round(n / total, 2),
                "risk": n / total >= RISK_SHARE and total >= MIN_RISK_CHANGES,
            }
        )
    knowledge.sort(key=lambda r: (-r["share"], -r["commits"], r["module"]))
    return {
        "version": SNAPSHOT_VERSION,
        "sha": facts.sha,
        "package": facts.package,
        "languages": facts.languages,
        "modules": sorted(facts.modules),
        "lines": {k: m.lines for k, m in facts.modules.items()},
        "dependencies": facts.dep_specs,
        "interfaces": [[f, ops] for f, ops in facts.interfaces],
        "hotspots": hotspots[:MAX_HOTSPOTS],
        "knowledge": knowledge,
        "tests": sorted(test_modules),
        "untested": sorted(
            k for k in facts.modules if k not in test_modules and k not in tested
        ),
        "cycles": cycles({k: set(m.imports) for k, m in facts.modules.items()}),
        "work_items": dict(sorted(work.items())),
        "keyless": {
            "commits": keyless_total,
            "total": sum(1 for c in facts.commits if c.day >= since),
            "modules": dict(sorted(keyless_modules.items())),
        },
        "history_days": _code.HISTORY_DAYS,
    }


# -- the wiki side --------------------------------------------------------------


def _norm_path(text: str) -> str:
    return _PARAM_RE.sub("{}", text)


def wiki_pages(root: Path) -> dict[str, tuple[str, dict[str, Any], str]]:
    """Every wiki page outside ``wiki/code``: stem -> (rel, frontmatter, text)."""
    out: dict[str, tuple[str, dict[str, Any], str]] = {}
    wiki = root / "wiki"
    for p in sorted(wiki.rglob("*.md")):
        rel = p.relative_to(root).as_posix()
        if rel.startswith(_code.CODE_DIR + "/") or rel in _NOT_READ:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        fm, _ = split_page(text)
        out[p.stem] = (rel, fm if isinstance(fm, dict) else {}, text)
    return out


def _values(v: Any) -> list[str]:
    if v is None:
        return []
    items = v if isinstance(v, list) else [v]
    return [link_name(x) for x in items if str(x).strip()]


def platform_corpus(
    pages: dict[str, tuple[str, dict[str, Any], str]], platform: str | None
) -> dict[str, str]:
    """The platform page, pages that name it, and pages it links to."""
    if not platform:
        return {}
    names = _names(pages)
    want = names.get(fold(platform), platform)
    out: dict[str, str] = {}
    own = pages.get(want)
    linked: set[str] = set()
    if own:
        out[want] = own[2]
        linked = {names.get(fold(x), "") for x in wikilinks(own[2])}
    for stem, (rel, fm, text) in pages.items():
        if stem in out:
            continue
        if any(names.get(x) == want for x in _values(fm.get("platforms"))) or any(
            names.get(fold(x)) == want for x in wikilinks(text)
        ):
            out[stem] = text
        elif stem in linked and not rel.startswith(_NOT_SPEC):
            out[stem] = text  # a design page or meeting the platform links to
    return out


_NOT_SPEC = ("wiki/people/", "wiki/orgs/", "wiki/organisations/", "wiki/organizations/")


def _names(pages: dict[str, tuple[str, dict[str, Any], str]]) -> dict[str, str]:
    """Folded stem, title and aliases -> the page's stem."""
    out: dict[str, str] = {}
    for stem, (_, fm, _) in pages.items():
        keys = [stem, str(fm.get("title") or "")]
        aliases = fm.get("aliases") or []
        keys += [str(a) for a in (aliases if isinstance(aliases, list) else [aliases])]
        for k in keys:
            if k.strip():
                out.setdefault(fold(k.strip()), stem)
    return out


def functional(
    snap: dict[str, Any],
    pages: dict[str, tuple[str, dict[str, Any], str]],
    platform: str | None,
) -> dict[str, Any]:
    corpus = platform_corpus(pages, platform)
    work = snap.get("work_items") or {}
    prefixes = {k.split("-")[0] for k in work}
    mentioned: dict[str, list[str]] = defaultdict(list)  # key -> pages naming it
    for stem, (_, _, text) in pages.items():
        for k in sorted(set(_code._ISSUE_RE.findall(text))):
            mentioned[k].append(stem)
    in_corpus: dict[str, list[str]] = defaultdict(list)
    for stem, text in corpus.items():
        for k in sorted(set(_code._ISSUE_RE.findall(text))):
            if k.split("-")[0] in prefixes:  # no commit keys: no project to match
                in_corpus[k].append(stem)
    no_code = [
        {"key": k, "pages": sorted(v)}
        for k, v in sorted(in_corpus.items())
        if k not in work
    ]
    docs = _norm_path("\n".join(corpus.values()))
    undocumented = []
    documented = 0
    for f, ops in snap.get("interfaces") or []:
        for op in ops:
            _, _, path = op.partition(" ")
            if not path.startswith("/"):
                continue  # .proto and GraphQL entries
            if _norm_path(path) in docs:
                documented += 1
            else:
                undocumented.append({"operation": op, "file": f})
    trace = sorted(
        (
            {
                "key": k,
                "commits": w["commits"],
                "modules": w["modules"],
                "first": w["first"],
                "last": w["last"],
                "pages": mentioned.get(k, []),
            }
            for k, w in work.items()
        ),
        key=lambda r: (r["last"] or "", r["key"]),
        reverse=True,
    )
    keyless = snap.get("keyless") or {}
    only_keyless = sorted(
        k
        for k, n in (keyless.get("modules") or {}).items()
        if n and not any(k in w["modules"] for w in work.values())
    )
    return {
        "corpus": sorted(corpus),
        "no_code": no_code,
        "undocumented": undocumented,
        "documented": documented,
        "trace": trace[:MAX_TRACE],
        "work_items": len(work),
        "keyless_commits": keyless.get("commits", 0),
        "commits": keyless.get("total", 0),
        "keyless_modules": only_keyless,
    }


def _tech_found(tech: str, snap: dict[str, Any]) -> bool:
    t = re.sub(r"[^a-z0-9+#]", "", tech.lower())
    if not t:
        return True
    if any(re.sub(r"[^a-z0-9+#]", "", lang.lower()) == t for lang in snap["languages"]):
        return True
    for deps in (snap.get("dependencies") or {}).values():
        for d in deps:
            name = re.sub(r"[^a-z0-9+#]", "", d.lower())
            if name == t or (len(t) >= 3 and t in name):  # "go" is not in "django"
                return True
    return False


def drift(
    name: str,
    platform: str | None,
    snap: dict[str, Any],
    pages: dict[str, tuple[str, dict[str, Any], str]],
    others: dict[str, tuple[str | None, dict[str, Any]]],
) -> dict[str, Any]:
    fm = pages[platform][1] if platform and platform in pages else {}
    techs = fm.get("technologies") or []
    techs = techs if isinstance(techs, list) else [techs]
    missing = [
        _code.safe(str(t))
        for t in techs
        if str(t).strip() and not _tech_found(str(t), snap)
    ]
    connects = {fold(x) for x in _values(fm.get("connects_to"))}
    mine = {
        _dep_key(d) for deps in (snap.get("dependencies") or {}).values() for d in deps
    }
    unmapped = []
    for other, (oplat, osnap) in sorted(others.items()):
        pkg = osnap.get("package") or ""
        if not pkg or other == name or _dep_key(pkg) not in mine:
            continue
        if (
            platform
            and oplat
            and fold(oplat) != fold(platform)
            and fold(oplat) not in connects
        ):
            unmapped.append({"repository": other, "package": pkg, "platform": oplat})
    return {
        "technologies_missing": missing,
        "unmapped": unmapped,
        "cycles": snap.get("cycles") or [],
    }


def shared_dependencies(
    name: str,
    snap: dict[str, Any],
    others: dict[str, tuple[str | None, dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Libraries this repository shares with other bound ones, with their specs."""
    rows = []
    for eco, deps in sorted((snap.get("dependencies") or {}).items()):
        for dep, spec in sorted(deps.items(), key=lambda kv: kv[0].casefold()):
            specs = {name: spec}
            for other, (_, osnap) in others.items():
                if other == name:
                    continue
                for oname, ospec in (
                    (osnap.get("dependencies") or {}).get(eco) or {}
                ).items():
                    if _dep_key(oname) == _dep_key(dep):
                        specs[other] = ospec
            if len(specs) > 1:
                distinct = {s for s in specs.values() if s}
                rows.append(
                    {
                        "ecosystem": eco,
                        "name": dep,
                        "specs": dict(sorted(specs.items())),
                        "differs": len(distinct) > 1,
                    }
                )
    return rows


# -- the report -----------------------------------------------------------------


def report(
    home: Path,
    root: Path,
    name: str,
    rc: Any,
    all_repos: dict[str, Any],
    snap: dict[str, Any] | None = None,
    pages: dict[str, tuple[str, dict[str, Any], str]] | None = None,
    stems: dict[str, str] | None = None,
) -> dict[str, Any]:
    """The whole analysis of one repository, as JSON."""
    state = _code.load_state(home, name)
    snap = snap if snap is not None else state.get("analysis")
    if not snap:
        raise _code.CodeError(
            f"{name}: no analysis yet; run `fathom code sync {name} --full`"
        )
    pages = pages if pages is not None else wiki_pages(root)
    platform = (getattr(rc, "platform", None) or "").strip() or None
    others: dict[str, tuple[str | None, dict[str, Any]]] = {}
    for other, orc in all_repos.items():
        if other == name:
            continue
        osnap = _code.load_state(home, other).get("analysis")
        if osnap:
            others[other] = ((orc.platform or "").strip() or None, osnap)
    stems = dict(stems if stems is not None else state.get("stems") or {})
    names = _names(pages)
    people = {
        k: stem
        for k, stem in names.items()
        if pages[stem][0].startswith("wiki/people/")
        or pages[stem][1].get("type") == "person"
    }
    return {
        "repository": name,
        "platform": platform,
        "sha": snap["sha"],
        "url": getattr(rc, "url", None),
        "page": analysis_stem(name),
        "repo_page": _code.repo_page_stem(name),
        "module_pages": {
            k: stems.get(k) or _code.module_page_stem(name, k) for k in snap["modules"]
        },
        "people": {
            r["top"]: people[fold(r["top"])]
            for r in snap["knowledge"]
            if fold(r["top"]) in people
        },
        "modules": len(snap["modules"]),
        "hotspots": snap["hotspots"],
        "knowledge": snap["knowledge"],
        "untested": snap["untested"],
        "tests": snap["tests"],
        "dependencies": shared_dependencies(name, snap, others),
        "dependency_count": sum(
            len(d) for d in (snap.get("dependencies") or {}).values()
        ),
        "functional": functional(snap, pages, platform),
        "drift": drift(name, platform, snap, pages, others),
        "history_days": snap.get("history_days", _code.HISTORY_DAYS),
    }


def _mod(r: dict[str, Any], key: str, *, cell: bool = False) -> str:
    """A link to a module page; in a table cell with no ``|`` alias."""
    stem = r["module_pages"].get(key)
    label = _code._module_label(key)
    if not stem:
        return f"`{label}`"
    return f"[[{stem}]]" if cell else f"[[{stem}|{label}]]"


def render(r: dict[str, Any]) -> str:
    """The ``code-analysis`` block."""
    f = r["functional"]
    d = r["drift"]
    risky = [k for k in r["knowledge"] if k.get("risk")]
    days = r["history_days"]
    ops = len(f["undocumented"]) + f["documented"]
    pct = int(RISK_SHARE * 100)
    code_modules = r["modules"] - len(r["tests"])
    out = [
        (
            f"Commit `{r['sha'][:12]}` of [[{r['repo_page']}]], the last {days} "
            "days of history, and the wiki as it is now."
        ),
        "",
        "| Measure | Value |",
        "|---|---|",
        f"| Work items named on the platform with no commit | {len(f['no_code'])} |",
        f"| Commits with no work item | {f['keyless_commits']} of {f['commits']} |",
        f"| API operations no page documents | {len(f['undocumented'])} of {ops} |",
        f"| Modules ({MIN_RISK_CHANGES}+ changes) where one person made ≥{pct}% | "
        + f"{len(risky)} of "
        + f"{len(r['knowledge'])} |",
        f"| Modules no test reaches | {len(r['untested'])} of {code_modules} |",
        f"| Import cycles | {len(d['cycles'])} |",
        "",
        "### Specification against implementation",
        "",
    ]
    if r["platform"]:
        out.append(
            f"Read against [[{r['platform']}]] and the {len(f['corpus'])} pages that "
            "name it or that it links to."
        )
    else:
        out.append("No platform is bound, so there is no specification to compare.")
    out.append("")
    if f["no_code"]:
        out.append("**Work items with no commit** (asked for, not seen in the code):")
        out.append("")
        for row in f["no_code"][:MAX_LIST]:
            pages = ", ".join(f"[[{p}]]" for p in row["pages"][:4])
            out.append(f"- {row['key']}: named in {pages}")
        out.append("")
    if f["undocumented"]:
        out.append("**API operations no page documents:**")
        out.append("")
        for row in f["undocumented"][:MAX_LIST]:
            out.append(
                f"- `{row['operation']}` ({_code._link(r['url'], r['sha'], row['file'])})"
            )
        out.append("")
    if f["keyless_modules"]:
        out.append(
            "**Changed only by commits with no work item:** "
            + ", ".join(_mod(r, k) for k in f["keyless_modules"][:MAX_LIST])
        )
        out.append("")
    if not (f["no_code"] or f["undocumented"] or f["keyless_modules"]):
        out += ["Nothing to report.", ""]
    out += ["### Delivery trace", ""]
    if f["trace"]:
        out += [
            "| Work item | Commits | Last | Modules | Named in |",
            "|---|---|---|---|---|",
        ]
        for row in f["trace"]:
            mods = ", ".join(_mod(r, k, cell=True) for k in row["modules"][:6]) or "–"
            pages = ", ".join(f"[[{p}]]" for p in row["pages"][:4]) or "–"
            out.append(
                f"| {row['key']} | {row['commits']} | {row['last']} | {mods} | {pages} |"
            )
    else:
        out.append("No commit subject names a work item.")
    out += ["", "### Hotspots", ""]
    if r["hotspots"]:
        out.append(
            "Files changed twice or more, by changes times lines: where change "
            "keeps landing on a lot of code."
        )
        out += [
            "",
            "| File | Module | Changes | Lines | People |",
            "|---|---|---|---|---|",
        ]
        for h in r["hotspots"]:
            link = _code._link(r["url"], r["sha"], h["file"])
            out.append(
                f"| {link} | {_mod(r, h['module'], cell=True)} | {h['commits']} | {h['lines']} | {h['authors']} |"
            )
    else:
        out.append(
            f"No file changed {MIN_HOTSPOT_CHANGES} or more times in the period."
        )
    out += ["", "### Knowledge risk", ""]
    if risky:
        out += [
            "| Module | Changes | People | Bus factor | Mostly |",
            "|---|---|---|---|---|",
        ]
        for k in risky[:MAX_LIST]:
            who = r["people"].get(k["top"])
            who = f"[[{who}]]" if who else k["top"]
            out.append(
                f"| {_mod(r, k['module'], cell=True)} | {k['commits']} | {k['authors']} | "
                f"{k['bus_factor']} | {who} ({int(k['share'] * 100)}%) |"
            )
    else:
        out.append("No module is mostly one person's work.")
    out += ["", "### Test presence", ""]
    if r["untested"]:
        out.append(
            "No test imports these modules and none sits in them: "
            + ", ".join(_mod(r, k) for k in r["untested"][:MAX_LIST])
        )
    elif r["modules"]:
        out.append("Every module is reached by a test.")
    out += ["", "### Dependencies", ""]
    out.append(f"{r['dependency_count']} declared.")
    if r["dependencies"]:
        out += [
            "",
            "| Library | Here and elsewhere | Versions differ |",
            "|---|---|---|",
        ]
        for row in r["dependencies"][:MAX_LIST]:
            specs = "; ".join(
                f"{repo} `{(s or 'any').replace('|', '¦')}`"
                for repo, s in row["specs"].items()
            )
            out.append(
                f"| {row['name']} ({row['ecosystem']}) | {specs} | {'yes' if row['differs'] else 'no'} |"
            )
    out += ["", "### Architecture drift", ""]
    items = []
    for t in d["technologies_missing"]:
        items.append(
            f"- {t} is listed on [[{r['platform']}]] but not found in the code."
        )
    for u in d["unmapped"]:
        items.append(
            f"- The code depends on `{u['package']}` ({u['repository']}, [[{u['platform']}]]), "
            f"but [[{r['platform']}]] does not list it under `connects_to`."
        )
    for c in d["cycles"]:
        items.append("- Import cycle: " + " → ".join(_mod(r, k) for k in [*c, c[0]]))
    out += items or ["The code agrees with the platform page."]
    return "\n".join(out)


def _write(
    home: Path, root: Path, name: str, rc: Any, r: dict[str, Any], today: date
) -> tuple[str, bool]:
    rel = _code.page_path(name, analysis_stem(name))
    fields: dict[str, Any] = {
        "type": "code-analysis",
        "title": f"{name}: analysis",
        "repository": f"[[{_code.repo_page_stem(name)}]]",
        "commit": r["sha"],
        "updated": today.isoformat(),
    }
    if r["platform"]:
        fields["platforms"] = [f"[[{r['platform']}]]"]
    path = root / rel
    if path.exists():  # only the date moved: leave the page alone
        fm, _ = split_page(path.read_text(encoding="utf-8"))
        if fm.get("updated"):
            fields["updated"] = fm["updated"]
        probe = dict(fields)
        changed = _code._write_page(
            root,
            rel,
            probe,
            "",
            "",
            render(r),
            block_name=BLOCK,
            intro_heading="Reading it",
            block_heading="Findings",
            dry_run=True,
        )
        if not changed:
            return rel, False
        fields["updated"] = today.isoformat()
    changed = _code._write_page(
        root,
        rel,
        fields,
        f"{name}: analysis",
        "(Not read yet: the code-analyst agent or you write what matters here.)",
        render(r),
        block_name=BLOCK,
        intro_heading="Reading it",
        block_heading="Findings",
    )
    return rel, changed


def write_analysis(
    home: Path,
    root: Path,
    name: str,
    rc: Any,
    all_repos: dict[str, Any],
    snap: dict[str, Any],
    today: date,
    *,
    stems: dict[str, str] | None = None,
) -> tuple[str, bool]:
    """Write the analysis page in a sync (the caller holds the lock and commits)."""
    r = report(home, root, name, rc, all_repos, snap=snap, stems=stems)
    return _write(home, root, name, rc, r, today)


def analyse_repo(
    home: Path,
    vault: Vault,
    name: str,
    rc: Any,
    all_repos: dict[str, Any],
    *,
    today: date | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Work the analysis out again from the saved snapshot and the wiki now.

    Returns the report and the vault commit (None when nothing changed).
    """
    today = today or date.today()
    with vault.lock():
        vault.commit_owner_edits()
        r = report(home, vault.root, name, rc, all_repos)
        rel = _code.page_path(name, analysis_stem(name))
        try:
            rel, changed = _write(home, vault.root, name, rc, r, today)
            if not changed:
                return r, None
            vault.append_log(
                "code-analysis",
                f"{name} at {r['sha'][:12]}",
                f"- [[{analysis_stem(name)}]]",
                today=today,
            )
            return r, vault.commit(f"code: analysis of {name}")
        except BaseException:
            _code._restore(vault, [rel, "wiki/log.md"])
            raise
