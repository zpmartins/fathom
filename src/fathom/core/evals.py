"""The owner's evaluation set (F-024): questions the wiki should answer well.

A question file (YAML, a list) holds questions with what a good answer must
show. Each question has a category from LongMemEval's five abilities:
``extraction``, ``multi-session``, ``temporal``, ``knowledge-update`` and
``abstention``::

    - id: tidepool-lead
      category: extraction
      question: Who is the tech lead of Tidepool?
      expect: [Lena Fischer]      # every term must appear in the answer
      cite: [tidepool]            # every page must be cited as [[page]]
    - id: unknown-budget
      category: abstention
      question: What is the 2028 budget for Harbor?
      abstain: true               # a good answer says the wiki has nothing

Scoring needs no model: terms and citations are matched after folding case
and accents; a cited page must exist; each sentence that cites a page must
share at least one word of four letters or more with that page (a cheap check
that the citation is about the claim, not proof of it); an abstention must say
it found nothing. Running the questions calls the model, one fresh thread per
question, so it is an owner run (``fathom eval``). Results are saved as JSON in
``<home>/evals/`` and the latest is shown with the wiki health.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from fathom.core.text import fold, split_page, wikilinks
from fathom.core.vault import Vault

CATEGORIES = (
    "extraction",
    "multi-session",
    "temporal",
    "knowledge-update",
    "abstention",
)
EVALS_FILE = "evals.yaml"
RESULTS_DIR = "evals"
DEMO_SET = Path(__file__).resolve().parent.parent / "resources" / "evals" / "demo.yaml"
PROMPT = (
    "Answer this question from the wiki only, citing the pages you used as "
    "[[page]] links. If the wiki does not say, answer that it has nothing on "
    "it. Do not write or save anything.\n\nQuestion: {question}"
)
_ABSTAIN = re.compile(
    r"\b(nothing (on|about)|no (information|record|mention|page)s?|"
    r"(does|do|did) not (say|mention|cover|contain|record)|doesn't (say|mention|cover)|"
    r"not (found|recorded|mentioned)|could(n't| not) find|don't know|do not know|"
    r"has no\b|no data)",
    re.IGNORECASE,
)
_WORD = re.compile(r"[^\W\d_]{4,}", re.UNICODE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_STOP_WORDS = """
about also and are been being but can could did does from had has have into
its just more most much must not only other over said same some such than that
the their them then there these they this those very was were what when where
which while who whom will with would your page pages wiki source sources
according
"""
_STOP = {fold(w) for w in _STOP_WORDS.split()}


class EvalError(ValueError):
    """The question file is missing or malformed."""


@dataclass
class Question:
    id: str
    category: str
    question: str
    expect: list[str] = field(default_factory=list)
    cite: list[str] = field(default_factory=list)
    abstain: bool = False


def _strings(value: Any, where: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(v, (str, int, float)) for v in value):
        return [str(v) for v in value]
    raise EvalError(f"{where}: must be a list of strings")


def load_questions(path: Path) -> list[Question]:
    """Read and check a question file."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise EvalError(f"no question file at {path}") from None
    except (OSError, yaml.YAMLError) as e:
        raise EvalError(f"{path}: {e}") from None
    if not isinstance(data, list) or not data:
        raise EvalError(f"{path}: expected a non-empty list of questions")
    out: list[Question] = []
    ids: set[str] = set()
    for n, item in enumerate(data, 1):
        where = f"{path.name}, question {n}"
        if not isinstance(item, dict):
            raise EvalError(f"{where}: expected a mapping")
        qid = str(item.get("id") or f"q{n}")
        if qid in ids:
            raise EvalError(f"{where}: duplicate id {qid!r}")
        ids.add(qid)
        category = str(item.get("category") or "")
        if category not in CATEGORIES:
            raise EvalError(f"{where}: category must be one of {', '.join(CATEGORIES)}")
        text = item.get("question")
        if not isinstance(text, str) or not text.strip():
            raise EvalError(f"{where}: question is required")
        q = Question(
            id=qid,
            category=category,
            question=text.strip(),
            expect=_strings(item.get("expect"), where + ", expect"),
            cite=_strings(item.get("cite"), where + ", cite"),
            abstain=bool(item.get("abstain", category == "abstention")),
        )
        if not q.abstain and not (q.expect or q.cite):
            raise EvalError(f"{where}: give expect or cite (or abstain: true)")
        out.append(q)
    return out


def _page_texts(vault: Vault) -> tuple[dict[str, str], dict[str, str]]:
    """Every wiki page's text by folded stem, and folded stem or title -> stem.

    A link names a page by its file name or its title, as the graph reads it.
    """
    texts: dict[str, str] = {}
    names: dict[str, str] = {}
    wiki = vault.root / "wiki"
    if not wiki.is_dir():
        return texts, names
    for f in sorted(wiki.rglob("*.md")):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        stem = fold(f.stem)
        if stem in texts:
            continue
        texts[stem] = text
        names.setdefault(stem, stem)
    for stem, text in texts.items():
        title = split_page(text)[0].get("title")
        if title:
            names.setdefault(fold(str(title).strip()), stem)
    return texts, names


def _terms(text: str) -> set[str]:
    return {w for w in (fold(m) for m in _WORD.findall(text)) if w not in _STOP}


def _target(link: str) -> str:
    """A cited page's folded name: ``[[wiki/people/ana.md]]`` and ``[[ana]]`` alike."""
    name = PurePosixPath(link.strip()).name
    return fold(name.removesuffix(".md"))


def score_answer(
    q: Question,
    answer: str,
    pages: dict[str, str],
    names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Score one answer.

    ``pages`` maps folded page stems to their text; ``names`` maps any folded
    name a link may use (a stem or a title) to its stem, so ``[[Atlas
    steering]]`` and ``[[2026-12-09-atlas-steering]]`` are the same page, in
    the answer and in the question's ``cite`` alike.
    """
    aliases = names or {}

    def page_of(link: str) -> str:
        key = _target(link)
        return aliases.get(key, key)

    text = fold(answer)
    cited = [page_of(t) for t in wikilinks(answer)]
    checks: dict[str, bool] = {}
    missing_terms = [t for t in q.expect if fold(t) not in text]
    missing_cites = [c for c in q.cite if page_of(c) not in cited]
    unknown = sorted({c for c in cited if c not in pages})
    unsupported: list[str] = []
    for sentence in _SENTENCE.split(answer):
        links = [page_of(t) for t in wikilinks(sentence)]
        if not links:
            continue
        words = _terms(re.sub(r"\[\[[^\]]*\]\]", " ", sentence))
        if not words:
            continue
        for link in links:
            page = pages.get(link)
            if page is not None and not (words & _terms(page)):
                unsupported.append(link)
    if q.abstain:
        checks["abstained"] = bool(_ABSTAIN.search(answer))
    else:
        checks["terms"] = not missing_terms
        checks["citations"] = not missing_cites
        checks["cites_something"] = bool(cited)
    checks["citations_exist"] = not unknown
    checks["citations_on_topic"] = not unsupported
    return {
        "id": q.id,
        "category": q.category,
        "question": q.question,
        "answer": answer,
        "passed": all(checks.values()),
        "checks": checks,
        "missing_terms": missing_terms,
        "missing_citations": missing_cites,
        "unknown_citations": unknown,
        "off_topic_citations": sorted(set(unsupported)),
    }


@dataclass
class EvalRun:
    started: str
    file: str
    results: list[dict[str, Any]]

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r["passed"])

    def by_category(self) -> dict[str, tuple[int, int]]:
        out: dict[str, list[int]] = {}
        for r in self.results:
            c = out.setdefault(r["category"], [0, 0])
            c[0] += r["passed"]
            c[1] += 1
        return {k: (v[0], v[1]) for k, v in out.items()}

    def as_json(self) -> dict[str, Any]:
        return {
            "started": self.started,
            "file": self.file,
            "passed": self.passed,
            "total": len(self.results),
            "by_category": [
                {"category": c, "passed": p, "total": t}
                for c, (p, t) in sorted(
                    self.by_category().items(), key=lambda kv: CATEGORIES.index(kv[0])
                )
            ],
            "results": self.results,
        }


# ``ask(question_text) -> (answer, stopped reason or None)``
Asker = Callable[[str], tuple[str, str | None]]


def run_eval(
    vault: Vault,
    questions: Iterable[Question],
    ask: Asker,
    file: str = "",
    on_result: Callable[[dict[str, Any]], None] | None = None,
) -> EvalRun:
    """Ask each question through ``ask`` and score the answers."""
    run = EvalRun(
        started=datetime.now().astimezone().isoformat(timespec="seconds"),
        file=file,
        results=[],
    )
    for q in questions:
        answer, stopped = ask(PROMPT.format(question=q.question))
        result = score_answer(q, answer or "", *_page_texts(vault))
        if stopped:
            result["passed"] = False
            result["stopped"] = stopped
        run.results.append(result)
        if on_result is not None:
            on_result(result)
    return run


def save_run(home: Path, run: EvalRun) -> Path:
    """Write the run to ``<home>/evals/<timestamp>.json``; return the path."""
    out = home / RESULTS_DIR
    out.mkdir(parents=True, exist_ok=True)
    stamp = run.started[:19].replace(":", "").replace("-", "").replace("T", "-")
    path = out / f"{stamp}.json"
    n = 1
    while path.exists():
        n += 1
        path = out / f"{stamp}-{n}.json"
    path.write_text(
        json.dumps(run.as_json(), indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return path


def latest_run(home: Path) -> dict[str, Any] | None:
    """The newest saved run, without the answers, or ``None``."""
    out = home / RESULTS_DIR
    if not out.is_dir():
        return None
    for path in sorted(out.glob("*.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or "results" not in data:
            continue
        failed = [
            {
                "id": r.get("id"),
                "category": r.get("category"),
                "question": r.get("question"),
            }
            for r in data.get("results", [])
            if not r.get("passed")
        ]
        return {
            "started": data.get("started"),
            "passed": data.get("passed", 0),
            "total": data.get("total", 0),
            "by_category": data.get("by_category", []),
            "failed": failed,
        }
    return None


def summary(run: EvalRun) -> str:
    lines = [f"Passed {run.passed} of {len(run.results)}"]
    for c, (p, t) in sorted(
        run.by_category().items(), key=lambda kv: CATEGORIES.index(kv[0])
    ):
        lines.append(f"  {c}: {p} of {t}")
    return "\n".join(lines)
