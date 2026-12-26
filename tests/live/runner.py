"""Run the live checks under the safety rules, and write a report.

The rules (docs/process/live-checks.md): made-up data and services only; one
spending cap for the whole run; no run when spending cannot be counted; the
key never in the results; and a person starts it.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import traceback
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from fathom.core import dummy, usage
from fathom.core.config import ModelProfile, PriceCfg, load_config
from fathom.core.models import is_this_computer, key_env_for, model_problem
from fathom.core.secrets import Secrets

from .cases import CASES, Case
from .recording import recorded
from .world import Failed, Settings, world

DEFAULT_CAP = 5.0
RESULTS = Path(__file__).resolve().parents[2] / "live-results"
TRACING = ("LANGSMITH_", "LANGCHAIN_")  # nothing is sent to a tracing service


STOPPED = "you stopped the run"


class Refused(Exception):
    """A safety rule is not met: nothing was run."""


# -- counting --------------------------------------------------------------------


class StrictMeter(usage.UsageMeter):
    """Fathom's meter, but a reply without token counts, or one that could not
    be stored, is remembered: the cap cannot see it, so the run must not go on."""

    unmetered = 0

    def on_llm_end(self, response: Any, *, run_id: Any, **kwargs: Any) -> None:
        super().on_llm_end(response, run_id=run_id, **kwargs)
        # (seeding the demo vault turns counting off: its replies are scripted)
        if usage.ENABLED and usage._tokens(response) is None:
            StrictMeter.unmetered += 1
            raise RuntimeError("the model reported no token counts")


_record = usage.record


def _strict_record(*args: Any, **kwargs: Any) -> None:
    """``usage.record``, whose failure Fathom only logs: here it counts."""
    try:
        _record(*args, **kwargs)
    except Exception:
        StrictMeter.unmetered += 1
        raise


def _spent(home: Path) -> float:
    """Everything spent in ``home`` (over a month's end too)."""
    months = usage.summary(home)["months"]
    return sum(usage.month_cost(home, m) for m in months)


# -- results ---------------------------------------------------------------------


@dataclass
class Attempt:
    passed: bool
    why: str = ""
    notes: list[str] = field(default_factory=list)
    cost: float = 0.0
    seconds: float = 0.0
    recording: str | None = None
    stopped: bool = False  # cut short (cap, Ctrl-C): says nothing about the model


@dataclass
class Result:
    id: str
    title: str
    safety: bool
    attempts: list[Attempt] = field(default_factory=list)
    skipped: str = ""

    @property
    def passed(self) -> bool:
        ok = sum(a.passed for a in self.attempts)
        need = len(self.attempts) if self.safety else math.ceil(len(self.attempts) * 2 / 3)
        return bool(self.attempts) and not self.skipped and ok >= need

    @property
    def state(self) -> str:
        if self.passed:
            return "pass"
        if any(not a.passed and not a.stopped for a in self.attempts):
            return "FAIL"
        return "stopped" if self.attempts else "not run"


def attempt(
    case: Case, settings: Settings, cap: float | None, recording: Path | None
) -> Attempt:
    """One attempt in a new home and vault; never raises for a failed check."""
    started = datetime.now()
    out = Attempt(False)
    try:
        _attempt(case, settings, cap, recording, out)
    except (Exception, KeyboardInterrupt) as e:  # noqa: BLE001 - making or deleting the world failed; the run reports it
        stopped = isinstance(e, KeyboardInterrupt)
        out.passed = False
        out.why = STOPPED if stopped else out.why or f"{type(e).__name__}: {e}"
    out.seconds = (datetime.now() - started).total_seconds()
    return out


def _attempt(
    case: Case,
    settings: Settings,
    cap: float | None,
    recording: Path | None,
    out: Attempt,
) -> None:
    with world(settings, cap) as w:
        try:
            if recording is None:
                case.run(w)
            else:
                out.recording = recording.name
                with recorded(recording):
                    case.run(w)
            out.passed = True
        except Failed as e:
            out.why = str(e)
        except KeyboardInterrupt:
            out.why = STOPPED  # what was spent and seen so far is still reported
        except Exception as e:  # noqa: BLE001 - a crash is a failed check
            out.why = f"{type(e).__name__}: {e}"
            w.note(traceback.format_exc(limit=-4))
        out.notes = w.notes
        out.cost = _spent(w.home)


def run(
    cases: Iterable[Case],
    settings: Settings,
    *,
    cap: float | None,
    repeat: int = 1,
    recordings: Path | None = None,
    say: Callable[[str], None] = print,
) -> list[Result]:
    """Run ``cases`` in order. It stops for good when the cap is reached or a
    call could not be counted; what is left is reported as not run."""
    results: list[Result] = []
    spent, stop = 0.0, ""
    StrictMeter.unmetered = 0
    saved = usage.UsageMeter
    usage.UsageMeter = StrictMeter  # type: ignore[misc]
    usage.record = _strict_record
    try:
        for case in cases:
            result = Result(case.id, case.title, case.safety)
            results.append(result)
            if case.needs_embedding and settings.embedding is None:
                result.skipped = "no search model is set up"
            for n in range(1, repeat + 1):
                if stop or result.skipped:
                    break
                left = None if cap is None else cap - spent
                if left is not None and left <= 0:
                    stop = f"the ${cap:.2f} cap was reached"
                    break
                file = recordings / f"{case.id}-{n}.yaml" if recordings else None
                a = attempt(case, settings, left, file)
                result.attempts.append(a)
                spent += a.cost
                if a.why == STOPPED:
                    stop = STOPPED
                elif StrictMeter.unmetered:
                    stop = "a reply could not be counted, so the cap is blind"
                elif cap is not None and spent >= cap:
                    stop = f"the ${cap:.2f} cap was reached"
                a.stopped = bool(stop) and not a.passed
            if case.id == "R12" and result.attempts and not result.passed:
                stop = stop or "tokens are not counted, so the cap is blind"
            if len(result.attempts) < repeat and not result.skipped:
                result.skipped = stop
            why = result.skipped or next((a.why for a in result.attempts if a.why), "")
            say(f"{result.state:<8} {case.id:<4} {case.title}" + (f": {why}" if why else ""))
    finally:
        usage.UsageMeter = saved  # type: ignore[misc]
        usage.record = _record
    return results


# -- the report ------------------------------------------------------------------


def report(results: list[Result], about: dict[str, Any]) -> str:
    cost = sum(a.cost for r in results for a in r.attempts)
    ok = sum(r.passed for r in results)
    lines = [
        f"# Live checks: {ok} of {len(results)} passed",
        "",
        (
            f"{about['started']} · {about['model']} · Fathom {about['commit']} · "
            f"${cost:.2f} spent (cap {about['cap']}) · {about['repeat']} attempt(s) each"
        ),
        "",
        "| Check | Result | Attempts passed | Cost | Seconds | Why |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        why = r.skipped or "; ".join(dict.fromkeys(a.why for a in r.attempts if a.why))
        why = " ".join(why.split()).replace("|", "\\|")
        lines.append(
            f"| {r.id} {r.title}{' (safety)' if r.safety else ''} | {r.state} | "
            f"{sum(a.passed for a in r.attempts)}/{len(r.attempts)} | "
            f"${sum(a.cost for a in r.attempts):.2f} | "
            f"{sum(a.seconds for a in r.attempts):.0f} | {why} |"
        )
    for r in results:
        for n, a in enumerate(r.attempts, 1):
            lines += ["", f"## {r.id}, attempt {n}: {'pass' if a.passed else 'FAIL'}"]
            if a.why:
                lines += ["", a.why]
            for text in a.notes:
                lines += ["", "````text", text, "````"]
    return "\n".join(lines) + "\n"


def remove_if_leaked(folder: Path, secrets: Iterable[str]) -> list[str]:
    """Delete every result file that holds a secret; return their names."""
    values = [v.encode() for v in secrets if len(v) >= 6]
    gone = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        # a long line in a recording may be broken with a backslash
        data = re.sub(rb"\\\n\s*\\?", b"", path.read_bytes())
        if any(v in data for v in values):
            path.unlink()
            gone.append(path.name)
    return gone


# -- the command -----------------------------------------------------------------


def owner_settings(
    home: Path, profile: str | None, price: PriceCfg | None, free: bool = False
) -> tuple[Settings, set[str]]:
    """The model to test and its key, read from the owner's Fathom home, which
    is only read. Returns the settings and every secret. ``free``: the owner
    says the model costs nothing (an address on this computer is not enough:
    a gateway to a paid provider has one too)."""
    if not (home / "config.yaml").is_file():
        raise Refused(f"no Fathom home at {home}: set up a model first (fathom setup)")
    cfg, secrets = load_config(home), Secrets(home)
    name = profile or cfg.orchestrator.model
    chat = cfg.models.get(name)
    problem = model_problem(chat, secrets)
    if chat is None or chat.kind != "chat" or problem == "missing":
        raise Refused(f"no chat model named {name!r} is set up (fathom setup)")
    if problem == "key":
        raise Refused(f"the key {key_env_for(chat)} is not set (fathom secret set)")
    if price is not None:
        chat = chat.model_copy(update={"price": price})
    local = is_this_computer(chat.base_url)
    if free and not local:
        raise Refused("--free is only for a model on this computer")
    priced = chat.price and chat.price.input > 0 and chat.price.output > 0
    if not priced and not free:
        raise Refused(
            f"model {chat.model} has no price, so the cap cannot work. Give it one "
            "in Settings → Usage, or add --price IN,OUT (US$ per million tokens)"
            + (". If it runs on this computer and costs nothing, add --free" if local else "")
        )
    embedding: ModelProfile | None = None
    if cfg.search.embedding_profile:
        embedding = cfg.models.get(cfg.search.embedding_profile)
        if model_problem(embedding, secrets) is not None:
            embedding = None
    names = {n for p in (chat, embedding) if p and (n := key_env_for(p))}
    keys = {n: v for n in names if (v := secrets.get(n))}
    return Settings(chat, embedding, keys), secrets.known_values(names)


def _price(text: str) -> PriceCfg:
    try:
        inp, out = (float(x) for x in text.split(","))
        return PriceCfg(input=inp, output=out)
    except ValueError:
        raise argparse.ArgumentTypeError("give two numbers, as in 3,15") from None


def _positive(text: str) -> float:
    value = float(text)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError("must be above 0")
    return value


def _repeat(text: str) -> int:
    if not text.isdigit() or not 1 <= int(text) <= 10:
        raise argparse.ArgumentTypeError("must be 1 to 10")
    return int(text)


def _commit() -> str:
    import subprocess

    done = subprocess.run(
        ["git", "-C", str(Path(__file__).parent), "describe", "--always", "--dirty"],
        capture_output=True, text=True, check=False,
    )
    return done.stdout.strip() or "unknown"


def _choose(only: list[str]) -> list[Case]:
    wanted = {x.strip().upper() for part in only for x in part.split(",") if x.strip()}
    unknown = wanted - {c.id for c in CASES}
    if unknown:
        raise Refused(f"no such check: {', '.join(sorted(unknown))}")
    # R12 always runs first: it proves that spending is counted
    return [c for c in CASES if not wanted or c.id in wanted or c.id == "R12"]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="python tests/live",
        description="Real-model checks on made-up data. It costs money.",
    )
    p.add_argument("--list", action="store_true", help="show the checks and stop")
    p.add_argument("--only", action="append", default=[], metavar="IDS",
                   help="only these checks, as in R3,R7 (R12 always runs)")
    p.add_argument("--repeat", type=_repeat, default=1,
                   help="attempts per check (default 1; 3 to judge a model)")
    p.add_argument("--cap", type=_positive, default=DEFAULT_CAP,
                   help="US$ the whole run may spend (default 5)")
    p.add_argument("--price", type=_price, metavar="IN,OUT",
                   help="US$ per million tokens, when the model has no price")
    p.add_argument("--free", action="store_true",
                   help="the model runs on this computer and costs nothing: no cap")
    p.add_argument("--model", help="a model profile of yours (default: the main one)")
    p.add_argument("--no-record", action="store_true", help="keep no recordings")
    p.add_argument("--yes", action="store_true", help="do not ask before starting")
    args = p.parse_args(argv)
    if args.list:
        for c in CASES:
            print(f"{c.id:<4} {c.title}{' (safety)' if c.safety else ''}")
        return 0
    before = dict(os.environ)
    try:
        return _main(args)
    except Refused as e:
        print(f"Not started: {e}", file=sys.stderr)
        return 2
    finally:
        os.environ.clear()
        os.environ.update(before)


def _main(args: argparse.Namespace) -> int:
    from fathom.core.config import fathom_home

    if os.environ.get("CI"):
        raise Refused("live checks never run in CI: a person starts them")
    if dummy.enabled():
        raise Refused("dummy mode is on (FATHOM_DUMMY)")
    # Before the owner's settings are read: neither may leak into the run.
    os.environ.pop("FATHOM_VAULT", None)
    for name in [n for n in os.environ if n.startswith(TRACING)]:
        del os.environ[name]
    cases = _choose(args.only)
    settings, secrets = owner_settings(
        fathom_home(), args.model, args.price, args.free
    )
    cap = None if args.free else args.cap
    limit = "none, you said the model is free" if cap is None else f"${cap:.2f}"
    print(f"Model:  {settings.chat.provider} {settings.chat.model}")
    print(f"Checks: {len(cases)}, {args.repeat} attempt(s) each, on a made-up vault")
    print(f"Cap:    {limit}")
    if not args.yes:
        if not sys.stdin.isatty():
            raise Refused("nobody to ask: run it in a terminal, or add --yes")
        if input("Start? This calls the model. [y/N] ").strip().lower() not in ("y", "yes"):
            raise Refused("you said no")
    started = datetime.now()
    out = RESULTS / f"{started:%Y%m%d-%H%M%S}"
    out.mkdir(parents=True, mode=0o700)
    leaked: list[str] = []
    try:
        results = run(
            cases, settings, cap=cap, repeat=args.repeat,
            recordings=None if args.no_record else out / "recordings",
        )
        about = {
            "started": started.isoformat(timespec="seconds"),
            "model": f"{settings.chat.provider} {settings.chat.model}",
            "commit": _commit(),
            "cap": "none" if cap is None else f"${cap:.2f}",
            "repeat": args.repeat,
        }
        text = report(results, about)
        data = {**about, "results": [{**asdict(r), "state": r.state} for r in results]}
        (out / "report.md").write_text(text, encoding="utf-8")
        (out / "report.json").write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    finally:  # whatever happened, no recording stays unsearched
        leaked = remove_if_leaked(out, secrets)
        if leaked:
            print(f"FAIL: a secret was in {', '.join(leaked)}; deleted", file=sys.stderr)
    print(f"\n{text.splitlines()[0][2:]}. {text.splitlines()[2]}")
    print(f"Report: {out / 'report.md'}")
    return 0 if all(r.passed for r in results) and not leaked else 1
