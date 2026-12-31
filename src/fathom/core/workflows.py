"""Agent workflows as a graph (F-043).

A workflow is a chain of steps the owner draws: an agent step sends a prompt
to one of Fathom's agents (or to Fathom itself) and its reply feeds the steps
after it; an approval stop waits until the owner says go on; a branch picks
the next step from what the step before it said. Workflows run locally on
LangGraph, the graph library Fathom's agents already use.

Workflows live in ``<home>/workflows/<name>.yaml``, beside the other
settings, so only the owner changes them (agents can't write Fathom's home,
ADR-0016). A step can only go to a step below it, so every run ends.

Each agent step is an ordinary turn on its own conversation
(``workflow-<run>-<step>``): its tools follow the owner's Run / Ask / Block
settings, and a tool that asks shows in Approvals like any other. The run
waits until that question is answered, then goes on when the owner presses
Continue. A step whose input came from a step that read outside content is
marked as having read it too, so the guard (F-044) still asks before
anything goes out.
"""

from __future__ import annotations

import contextlib
import json
import operator
import os
import re
import secrets
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Protocol, TypedDict

import yaml

if TYPE_CHECKING:
    from langchain_core.runnables import RunnableConfig

WORKFLOWS_DIR = "workflows"
RUNS_DB = "workflows.sqlite"
MAX_STEPS = 20
MAX_RULES = 6
MAX_PROMPT = 4000
MAX_TEXT = 400
MAX_INPUT = 4000
# A step's reply as later prompts see it; longer replies are cut.
MAX_FED = 8000
MAX_RUNS_LISTED = 50

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
STEP_RE = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_-]+)\s*\}\}")
END = "end"
RUN_PREFIX = "workflow-"
KINDS = ("agent", "remote", "approval", "branch")
RESERVED = {"input", END, "start"}
UNFINISHED = "(this step's turn did not finish: open its conversation to see why)"
# A run marked running whose process went away can be continued after this.
STALE_RUNNING_S = 30 * 60


class WorkflowError(ValueError):
    """A workflow that can't be saved or run, with the reason in plain words."""


@dataclass
class Rule:
    contains: str
    go: str


@dataclass
class Step:
    id: str
    kind: str  # agent | remote | approval | branch
    agent: str | None = None  # None: Fathom itself; a remote step: the remote agent
    prompt: str = ""
    text: str = ""  # what an approval stop asks the owner to check
    rules: list[Rule] = field(default_factory=list)
    otherwise: str | None = None  # a branch's target when no rule matches
    next: str | None = None  # None: the step below

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "kind": self.kind}
        if self.kind in ("agent", "remote"):
            out["agent"] = self.agent
            out["prompt"] = self.prompt
        elif self.kind == "approval":
            out["text"] = self.text
        else:
            out["rules"] = [asdict(r) for r in self.rules]
            out["otherwise"] = self.otherwise
        if self.kind != "branch":
            out["next"] = self.next
        return out


@dataclass
class Workflow:
    name: str
    description: str = ""
    input_label: str = ""
    steps: list[Step] = field(default_factory=list)

    def step(self, step_id: str) -> Step:
        for s in self.steps:
            if s.id == step_id:
                return s
        raise KeyError(step_id)

    def after(self, step: Step) -> str:
        """Where a step goes when nothing else says: its ``next``, else the
        step below it, else the end."""
        if step.next:
            return step.next
        i = self.steps.index(step)
        return self.steps[i + 1].id if i + 1 < len(self.steps) else END

    def targets(self, step: Step) -> list[str]:
        if step.kind == "branch":
            out = [r.go for r in step.rules]
            out.append(step.otherwise or self.after(step))
            return list(dict.fromkeys(out))
        if step.kind in ("approval", "remote"):  # stopping ends the run
            return list(dict.fromkeys([self.after(step), END]))
        return [self.after(step)]

    def agents(self) -> set[str]:
        return {s.agent for s in self.steps if s.kind == "agent" and s.agent}

    def remotes(self) -> set[str]:
        return {s.agent for s in self.steps if s.kind == "remote" and s.agent}

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_label": self.input_label,
            "steps": [s.to_json() for s in self.steps],
        }

    def to_data(self) -> dict[str, Any]:
        """The workflow in the file's shape."""
        data: dict[str, Any] = {}
        if self.description:
            data["description"] = self.description
        if self.input_label:
            data["input"] = self.input_label
        steps = []
        for s in self.steps:
            item: dict[str, Any] = {"id": s.id}
            if s.kind == "agent":
                if s.agent:
                    item["agent"] = s.agent
                item["prompt"] = s.prompt
            elif s.kind == "remote":
                item["remote"] = s.agent
                item["prompt"] = s.prompt
            elif s.kind == "approval":
                item["approval"] = s.text
            else:
                item["branch"] = [{"contains": r.contains, "go": r.go} for r in s.rules]
                if s.otherwise:
                    item["otherwise"] = s.otherwise
            if s.next and s.kind != "branch":
                item["next"] = s.next
            steps.append(item)
        data["steps"] = steps
        return data

    def to_yaml(self) -> str:
        return yaml.safe_dump(
            self.to_data(), sort_keys=False, allow_unicode=True, width=88
        )

    def mermaid(self) -> str:
        """The workflow as a Mermaid flowchart, for the screens and the docs."""
        lines = ["flowchart TD", '  start(["Start"])']
        for s in self.steps:
            label = _mermaid_label(s)
            if s.kind == "approval":
                lines.append(f'  {s.id}{{{{"{label}"}}}}')
            elif s.kind == "branch":
                lines.append(f'  {s.id}{{"{label}"}}')
            elif s.kind == "remote":
                lines.append(f'  {s.id}[["{label}"]]')
            else:
                lines.append(f'  {s.id}["{label}"]')
        lines.append('  end_(["End"])')
        if self.steps:
            lines.append(f"  start --> {self.steps[0].id}")
        for s in self.steps:
            if s.kind == "branch":
                for r in s.rules:
                    lines.append(
                        f'  {s.id} -- "{_quote(_short(r.contains, 24))}" --> {_node(r.go)}'
                    )
                lines.append(
                    f'  {s.id} -- "otherwise" --> {_node(s.otherwise or self.after(s))}'
                )
            elif s.kind == "approval":
                lines.append(f'  {s.id} -- "go on" --> {_node(self.after(s))}')
                lines.append(f'  {s.id} -. "stop" .-> end_')
            else:
                lines.append(f"  {s.id} --> {_node(self.after(s))}")
        return "\n".join(lines)


def _node(target: str) -> str:
    return "end_" if target == END else target


def _short(text: str, n: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _quote(text: str) -> str:
    return text.replace('"', "#quot;").replace("<", "#lt;").replace(">", "#gt;")


def _mermaid_label(s: Step) -> str:
    if s.kind == "agent":
        who = s.agent or "Fathom"
        return _quote(f"{s.id}: {who}")
    if s.kind == "remote":
        return _quote(f"{s.id}: remote") + "<br/>" + _quote(str(s.agent))
    if s.kind == "approval":
        return _quote(f"{s.id}: waits for you")
    return _quote(f"{s.id}?")


# -- reading and checking ----------------------------------------------------


def _text(value: Any, what: str, limit: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise WorkflowError(f"{what} must be text")
    value = value.strip()
    if required and not value:
        raise WorkflowError(f"{what} is empty")
    if len(value) > limit:
        raise WorkflowError(f"{what} is longer than {limit} characters")
    return value


def _target(value: Any, what: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise WorkflowError(f"{what} must be a step name or 'end'")
    return value.strip()


def parse(data: Any, name: str) -> Workflow:
    """Check a workflow and return it. Raises WorkflowError with the first
    problem, in words the owner can act on."""
    if not NAME_RE.match(name or ""):
        raise WorkflowError(
            "a workflow name uses small letters, digits and dashes (at most 40)"
        )
    if not isinstance(data, dict):
        raise WorkflowError("a workflow is a list of steps")
    wf = Workflow(
        name=name,
        description=_text(data.get("description"), "the description", MAX_TEXT),
        input_label=_text(data.get("input"), "the input label", MAX_TEXT),
    )
    raw = data.get("steps")
    if not isinstance(raw, list) or not raw:
        raise WorkflowError("a workflow needs at least one step")
    if len(raw) > MAX_STEPS:
        raise WorkflowError(f"a workflow has at most {MAX_STEPS} steps")
    seen: set[str] = set()
    for n, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise WorkflowError(f"step {n} is not a step")
        sid = item.get("id")
        if not isinstance(sid, str) or not STEP_RE.match(sid) or sid in RESERVED:
            raise WorkflowError(
                f"step {n} needs a name: small letters, digits and _ (at most 30), "
                "starting with a letter, not 'input', 'start' or 'end'"
            )
        if sid in seen:
            raise WorkflowError(f"two steps are called {sid!r}")
        seen.add(sid)
        kinds = [k for k in ("approval", "branch") if k in item]
        if "remote" in item:
            kinds.append("remote")
            if "agent" in item:
                kinds.append("agent")
        elif "prompt" in item or "agent" in item:
            kinds.append("agent")
        if len(kinds) != 1:
            raise WorkflowError(
                f"step {sid!r} must be one of: an agent step (prompt), a remote "
                "agent step (remote), an approval stop (approval) or a branch (branch)"
            )
        kind = kinds[0]
        step = Step(id=sid, kind=kind, next=_target(item.get("next"), f"{sid}'s next"))
        if kind == "agent":
            agent = item.get("agent")
            if agent is not None and (not isinstance(agent, str) or not agent.strip()):
                raise WorkflowError(f"step {sid!r}: the agent must be an agent's name")
            step.agent = agent.strip() if isinstance(agent, str) else None
            step.prompt = _text(
                item.get("prompt"), f"step {sid!r}'s prompt", MAX_PROMPT, required=True
            )
        elif kind == "remote":
            remote = item.get("remote")
            if not isinstance(remote, str) or not NAME_RE.match(remote.strip()):
                raise WorkflowError(f"step {sid!r}: 'remote' names a remote agent")
            step.agent = remote.strip()
            step.prompt = _text(
                item.get("prompt"), f"step {sid!r}'s message", MAX_PROMPT, required=True
            )
        elif kind == "approval":
            step.text = _text(
                item.get("approval"), f"step {sid!r}'s question", MAX_TEXT, required=True
            )
        else:
            rules = item.get("branch")
            if not isinstance(rules, list) or not rules:
                raise WorkflowError(f"branch {sid!r} needs at least one rule")
            if len(rules) > MAX_RULES:
                raise WorkflowError(f"branch {sid!r} has more than {MAX_RULES} rules")
            for r in rules:
                if not isinstance(r, dict):
                    raise WorkflowError(f"branch {sid!r} has a rule that is not a rule")
                contains = _text(
                    r.get("contains"), f"a rule of {sid!r}", MAX_TEXT, required=True
                )
                go = _target(r.get("go"), f"a rule of {sid!r}")
                if go is None:
                    raise WorkflowError(f"a rule of {sid!r} doesn't say where to go")
                step.rules.append(Rule(contains=contains, go=go))
            step.otherwise = _target(item.get("otherwise"), f"{sid}'s otherwise")
            if step.next:
                raise WorkflowError(f"branch {sid!r} uses 'otherwise', not 'next'")
        wf.steps.append(step)
    _check_links(wf)
    return wf


def _check_links(wf: Workflow) -> None:
    order = {s.id: i for i, s in enumerate(wf.steps)}
    for s in wf.steps:
        for t in wf.targets(s):
            if t == END:
                continue
            if t not in order:
                raise WorkflowError(f"step {s.id!r} goes to {t!r}, which isn't a step")
            if order[t] <= order[s.id]:
                raise WorkflowError(
                    f"step {s.id!r} goes back to {t!r}; a step can only go to a step "
                    "below it, so every run ends"
                )
        if s.kind in ("agent", "remote"):
            for ref in PLACEHOLDER_RE.findall(s.prompt):
                if ref == "input":
                    continue
                if ref not in order:
                    raise WorkflowError(
                        f"step {s.id!r} uses {{{{{ref}}}}}, but there is no such step"
                    )
                if order[ref] >= order[s.id]:
                    raise WorkflowError(
                        f"step {s.id!r} uses {{{{{ref}}}}}, which runs after it"
                    )
                if wf.step(ref).kind not in ("agent", "remote"):
                    raise WorkflowError(
                        f"step {s.id!r} uses {{{{{ref}}}}}, which is not an agent step"
                    )
    first = wf.steps[0]
    if first.kind == "branch":
        raise WorkflowError("a workflow can't start with a branch: it has nothing to look at")


def workflows_dir(home: Path) -> Path:
    return Path(home) / WORKFLOWS_DIR


def _path(home: Path, name: str) -> Path:
    if not NAME_RE.match(name or ""):
        raise WorkflowError(f"no workflow named {name!r}")
    return workflows_dir(home) / f"{name}.yaml"


def load(home: Path, name: str) -> Workflow:
    path = _path(home, name)
    if not path.is_file():
        raise WorkflowError(f"no workflow named {name!r}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise WorkflowError(f"{path.name} is not valid YAML: {e}") from None
    return parse(data, name)


def list_all(home: Path) -> tuple[list[Workflow], list[dict[str, str]]]:
    """Every workflow, and the files that don't load with the reason."""
    folder = workflows_dir(home)
    found: list[Workflow] = []
    errors: list[dict[str, str]] = []
    if not folder.is_dir():
        return found, errors
    for path in sorted(folder.glob("*.yaml")):
        try:
            found.append(load(home, path.stem))
        except WorkflowError as e:
            errors.append({"name": path.stem, "error": str(e)})
    return found, errors


def save(
    home: Path, name: str, data: Any, *, new: bool = False, source: str = "screen", note: str = ""
) -> Workflow:
    """Check and save a workflow (from the screens' JSON or a YAML file), and
    keep it as a version (``fathom.core.workflow_versions``)."""
    from fathom.core import workflow_versions

    wf = parse(from_screen(data), name)
    path = _path(home, name)
    with workflow_versions.saving:
        if new and path.exists():
            raise WorkflowError(f"a workflow named {name!r} already exists")
        # What is there now, if it was edited in the file or is from before
        # versions were kept, is a version of its own before it is replaced.
        workflow_versions.sync(home, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".yaml.tmp")
        tmp.write_text(wf.to_yaml(), encoding="utf-8")
        os.replace(tmp, path)
        workflow_versions.record(home, wf, source, note)
    return wf


def delete(home: Path, name: str) -> None:
    """Delete a workflow and its schedules. Its runs and versions stay, so
    ``fathom workflow restore`` can bring it back."""
    from fathom.core import workflow_schedules, workflow_versions

    path = _path(home, name)
    if not path.is_file():
        raise WorkflowError(f"no workflow named {name!r}")
    workflow_versions.sync(home, name)
    workflow_schedules.remove_all(home, name)
    path.unlink()


def from_screen(data: Any) -> Any:
    """The screens send steps as ``{"kind": ..., ...}``; turn them into the
    file's shape so one check covers both."""
    if not isinstance(data, dict) or not isinstance(data.get("steps"), list):
        return data
    if not any(isinstance(s, dict) and "kind" in s for s in data["steps"]):
        return data
    steps = []
    for s in data["steps"]:
        if not isinstance(s, dict):
            steps.append(s)
            continue
        kind = s.get("kind")
        item: dict[str, Any] = {"id": s.get("id")}
        if kind == "agent":
            if s.get("agent"):
                item["agent"] = s.get("agent")
            item["prompt"] = s.get("prompt", "")
        elif kind == "remote":
            item["remote"] = s.get("agent") or ""
            item["prompt"] = s.get("prompt", "")
        elif kind == "approval":
            item["approval"] = s.get("text", "")
        elif kind == "branch":
            item["branch"] = s.get("rules") or []
            if s.get("otherwise"):
                item["otherwise"] = s.get("otherwise")
        else:
            raise WorkflowError(f"step {s.get('id')!r} has no kind")
        if kind != "branch" and s.get("next"):
            item["next"] = s.get("next")
        steps.append(item)
    out = {k: v for k, v in data.items() if k not in ("steps", "input_label")}
    if "input_label" in data:
        out["input"] = data["input_label"]
    out["steps"] = steps
    return out


# -- running -------------------------------------------------------------------


class Runner(Protocol):
    def agent_step(self, run_id: str, step: Step, prompt: str, before: list[str]) -> Outcome: ...

    def remote_gate(self, step: Step, before: list[str]) -> tuple[str, str]: ...

    def remote_step(self, run_id: str, step: Step, prompt: str) -> Outcome: ...


@dataclass
class Outcome:
    output: str | None = None
    thread: str | None = None
    waiting: bool = False  # a tool in the step asked; answer it in Approvals
    report: dict[str, Any] | None = None  # a dry run's steps


def step_thread(run_id: str, step_id: str) -> str:
    return f"{run_id}-{step_id}"


def _merge(a: dict, b: dict) -> dict:
    return {**(a or {}), **(b or {})}


class State(TypedDict, total=False):
    input: str
    outputs: Annotated[dict, _merge]
    threads: Annotated[dict, _merge]
    reports: Annotated[dict, _merge]
    trail: Annotated[list, operator.add]
    last: str
    stopped: bool


def render(step: Step, state: State) -> str:
    """The prompt a step sends: placeholders filled; with no step placeholder, the run's
    input (first step) or the reply of the step before is added below."""
    outputs = state.get("outputs") or {}
    used = PLACEHOLDER_RE.findall(step.prompt)

    def fill(m: re.Match) -> str:
        ref = m.group(1)
        if ref == "input":
            return state.get("input") or "(no input was given)"
        if ref in outputs:
            return _fed(outputs[ref])
        return f"(the step {ref!r} did not run)"

    text = PLACEHOLDER_RE.sub(fill, step.prompt)
    if any(ref != "input" for ref in used):
        return text
    last = state.get("last")
    if last:
        return f"{text}\n\nThe previous step's result:\n{_fed(last)}"
    given = state.get("input")
    if given and "input" not in used:
        return f"{text}\n\n{given}"
    return text


def _fed(text: str) -> str:
    text = text or ""
    if len(text) <= MAX_FED:
        return text
    return text[:MAX_FED] + "\n[cut: the rest of this reply is not shown]"


def choose(step: Step, wf: Workflow, last: str | None) -> str:
    """A branch's target: the first rule whose words appear in the reply of
    the step before (case does not matter), else ``otherwise``."""
    text = (last or "").casefold()
    for r in step.rules:
        if r.contains.casefold() in text:
            return r.go
    return step.otherwise or wf.after(step)


def build_graph(wf: Workflow, runner: Runner, run_id: str, *, dry: bool, checkpointer: Any):
    from langgraph.graph import END as G_END
    from langgraph.graph import START, StateGraph
    from langgraph.types import interrupt

    def node_for(step: Step) -> Callable[..., dict]:  # a LangGraph node: (state) -> update
        if step.kind == "agent":

            def agent_node(state: State) -> dict:
                prompt = render(step, state)
                before = [t for t in (state.get("threads") or {}).values() if t]
                outcome = runner.agent_step(run_id, step, prompt, before)
                while outcome.waiting:
                    interrupt({"kind": "tool", "step": step.id, "thread": outcome.thread})
                    outcome = runner.agent_step(run_id, step, prompt, before)
                out = outcome.output or ""
                update: dict[str, Any] = {
                    "outputs": {step.id: out},
                    "threads": {step.id: outcome.thread},
                    "trail": [step.id],
                    "last": out,
                }
                if outcome.report is not None:
                    update["reports"] = {step.id: outcome.report}
                return update

            return agent_node
        if step.kind == "remote":

            def remote_node(state: State) -> dict:
                prompt = render(step, state)
                before = [t for t in (state.get("threads") or {}).values() if t]
                how, why = runner.remote_gate(step, before)
                if dry:
                    note = {
                        "allow": "would send it",
                        "ask": "would ask you before sending it",
                        "deny": "is blocked",
                    }[how]
                    out = f"dry run: the remote agent {step.agent} {note} ({why}). Message: {_fed(prompt)[:500]}"
                    return {"outputs": {step.id: out}, "trail": [step.id], "last": out}
                if how == "deny":
                    raise WorkflowError(f"step {step.id!r} is blocked: {why}")
                if how == "ask":
                    answer = interrupt(
                        {
                            "kind": "remote",
                            "step": step.id,
                            "agent": step.agent,
                            "text": f"Send this to the remote agent {step.agent}? ({why})",
                            "last": _fed(prompt),
                        }
                    )
                    if not (isinstance(answer, dict) and answer.get("decision") == "continue"):
                        return {
                            "outputs": {step.id: "you stopped the run before sending"},
                            "trail": [step.id],
                            "stopped": True,
                        }
                outcome = runner.remote_step(run_id, step, prompt)
                out = outcome.output or ""
                return {
                    "outputs": {step.id: out},
                    "threads": {step.id: outcome.thread},
                    "trail": [step.id],
                    "last": out,
                }

            return remote_node
        if step.kind == "approval":

            def approval_node(state: State) -> dict:
                if dry:
                    note = "dry run: a real run waits here for you"
                    return {"outputs": {step.id: note}, "trail": [step.id]}
                answer = interrupt(
                    {
                        "kind": "approval",
                        "step": step.id,
                        "text": step.text,
                        "last": _fed(state.get("last") or ""),
                    }
                )
                go = isinstance(answer, dict) and answer.get("decision") == "continue"
                return {
                    "outputs": {step.id: "you said go on" if go else "you stopped the run"},
                    "trail": [step.id],
                    "stopped": not go,
                }

            return approval_node

        def branch_node(state: State) -> dict:
            target = choose(step, wf, state.get("last"))
            label = "the end" if target == END else target
            return {"outputs": {step.id: f"went to {label}"}, "trail": [step.id]}

        return branch_node

    g = StateGraph(State)
    for s in wf.steps:
        g.add_node(s.id, node_for(s))
    g.add_edge(START, wf.steps[0].id)

    def dest(target: str) -> str:
        return G_END if target == END else target

    for s in wf.steps:
        if s.kind == "branch":

            def route(state: State, s: Step = s) -> str:
                return dest(choose(s, wf, state.get("last")))

            g.add_conditional_edges(s.id, route, sorted({dest(t) for t in wf.targets(s)}))
        elif s.kind in ("approval", "remote"):

            def stop_or_go(state: State, s: Step = s) -> str:
                return G_END if state.get("stopped") else dest(wf.after(s))

            g.add_conditional_edges(
                s.id, stop_or_go, sorted({dest(wf.after(s)), G_END})
            )
        else:
            g.add_edge(s.id, dest(wf.after(s)))
    return g.compile(checkpointer=checkpointer)


# -- the session runner and the dry-run runner -----------------------------------


def remote_gate(home: Path, step: Step, before: list[str]) -> tuple[str, str]:
    """``(allow|ask|deny, why)`` for a remote step: the agent's own setting,
    unset asks, and Run asks too once an earlier step read outside content."""
    from fathom.core import remote_agents
    from fathom.core.outside_content import OutsideContentGuard

    perm, why = remote_agents.decision(home, step.agent or "")
    if perm is None:
        return "ask", why
    if perm == "allow":
        guard = OutsideContentGuard(Path(home) / "state.sqlite")
        for t in before:
            try:
                seen = guard.sources(t)
            except Exception:  # noqa: BLE001 - fail closed
                seen = ("an earlier step",)
            if seen:
                return "ask", f"an earlier step read outside content ({', '.join(seen[:3])})"
    return perm, why


def remote_send(home: Path, run_id: str, step: Step, prompt: str) -> Outcome:
    from fathom.core import remote_agents
    from fathom.core.outside_content import OutsideContentGuard

    try:
        reply = remote_agents.send(home, step.agent or "", prompt)
    except remote_agents.RemoteAgentError as e:
        raise WorkflowError(f"remote agent {step.agent}: {e}") from None
    if not reply.ok:
        raise WorkflowError(reply.summary())
    # Its answer is outside content: steps that build on it are guarded.
    thread = step_thread(run_id, step.id)
    OutsideContentGuard(Path(home) / "state.sqlite").mark(
        thread, f"remote agent {step.agent}", "workflow"
    )
    return Outcome(output=reply.text, thread=thread)


class _RemoteMixin:
    session: Any

    def remote_gate(self, step: Step, before: list[str]) -> tuple[str, str]:
        return remote_gate(self.session.home, step, before)

    def remote_step(self, run_id: str, step: Step, prompt: str) -> Outcome:
        return remote_send(self.session.home, run_id, step, prompt)


class SessionRunner(_RemoteMixin):
    """Runs agent steps as turns of the owner's session."""

    def __init__(self, session: Any) -> None:
        self.session = session

    def agent_step(self, run_id: str, step: Step, prompt: str, before: list[str]) -> Outcome:
        from fathom.core.dry_run import request_text

        thread = step_thread(run_id, step.id)
        s = self.session
        if s.messages(thread):  # sent already: a resume looks at where it stands
            if s.pending(thread) is not None:
                return Outcome(thread=thread, waiting=True)
            reply = _last_reply(s.messages(thread)) or UNFINISHED
            return Outcome(output=reply, thread=thread)
        carry_outside(s.home, before, thread)
        result = s.send(thread, request_text(step.agent, prompt))
        if result.interrupt is not None:
            return Outcome(thread=thread, waiting=True)
        return Outcome(output=result.reply or "", thread=thread)


class DryRunner(_RemoteMixin):
    """Runs each agent step as a dry run (F-045): nothing goes out."""

    def __init__(self, session: Any) -> None:
        self.session = session

    def agent_step(self, run_id: str, step: Step, prompt: str, before: list[str]) -> Outcome:
        from fathom.core import dry_run

        if len(prompt) > dry_run.MAX_MESSAGE:  # a long reply passed on
            prompt = prompt[: dry_run.MAX_MESSAGE - 40] + "\n[cut for the dry run]"
        report = dry_run.run(self.session, prompt, step.agent)
        out = report.to_json()
        return Outcome(output=report.reply or "", thread=None, report=out)


def _last_reply(messages: list[Any]) -> str:
    from langchain_core.messages import AIMessage

    for msg in reversed(messages):
        if isinstance(msg, AIMessage):
            content = msg.content
            if isinstance(content, str):
                if content.strip():
                    return content
                continue
            parts = [
                p.get("text", "") if isinstance(p, dict) else str(p) for p in content or []
            ]
            text = "".join(parts)
            if text.strip():
                return text
    return ""


def carry_outside(home: Path, before: list[str], thread: str) -> None:
    """Mark ``thread`` as having read outside content when a step it builds
    on did: its prompt carries that step's reply."""
    from fathom.core.outside_content import OutsideContentGuard

    guard = OutsideContentGuard(Path(home) / "state.sqlite")
    for t in before:
        try:
            sources = guard.sources(t)
        except Exception:  # noqa: BLE001 - fail closed
            sources = ("an earlier workflow step (its record could not be read)",)
        for label in sources:
            guard.mark(thread, label, "workflow")


# -- runs ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    workflow TEXT NOT NULL,
    definition TEXT NOT NULL,
    input TEXT NOT NULL,
    started TEXT NOT NULL,
    updated TEXT NOT NULL,
    status TEXT NOT NULL,
    error TEXT
)
"""
# Added later: a database from before gets the columns (its rows stay NULL).
# The version of the workflow that ran, and the schedule that started it.
_NEW_COLUMNS = {"version": "INTEGER", "schedule": "TEXT"}
_VERSIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS versions (
    workflow TEXT NOT NULL,
    n INTEGER NOT NULL,
    saved TEXT NOT NULL,
    source TEXT NOT NULL,
    note TEXT NOT NULL,
    definition TEXT NOT NULL,
    PRIMARY KEY (workflow, n)
)
"""

_db_lock = threading.Lock()


@contextlib.contextmanager
def _db(home: Path):
    path = Path(home) / RUNS_DB
    if not path.exists():  # 0600: runs hold replies
        path.parent.mkdir(parents=True, exist_ok=True)
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
    conn = sqlite3.connect(path, check_same_thread=False, timeout=10)
    try:
        conn.execute(_SCHEMA)
        conn.execute(_VERSIONS_SCHEMA)
        _add_columns(conn)
        yield conn
    finally:
        conn.close()


def _add_columns(conn: sqlite3.Connection) -> None:
    have = {r[1] for r in conn.execute("PRAGMA table_info(runs)")}
    for column, kind in _NEW_COLUMNS.items():
        if column in have:
            continue
        try:
            conn.execute(f"ALTER TABLE runs ADD COLUMN {column} {kind}")
        except sqlite3.OperationalError as e:
            # another Fathom process added it first
            if "duplicate column" not in str(e):
                raise


@dataclass
class RunView:
    run_id: str
    workflow: str
    status: str  # done | waiting | stopped | failed | running
    started: str
    input: str
    results: list[dict[str, Any]]
    waiting: dict[str, Any] | None = None
    error: str | None = None
    dry: bool = False
    diagram: str = ""
    version: int | None = None  # which version of the workflow ran
    schedule: str | None = None  # the schedule that started it, if one did

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def new_run_id(name: str) -> str:
    return f"{RUN_PREFIX}{name}-{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"


def _check_agents(home: Path, wf: Workflow) -> None:
    from fathom.core import remote_agents
    from fathom.core.dry_run import enabled_agents

    known = enabled_agents(home)
    missing = sorted(a for a in wf.agents() if a not in known)
    if missing:
        raise WorkflowError(
            "these agents are missing or switched off: " + ", ".join(missing)
        )
    listed = set(remote_agents.listed_names(home))
    unknown = sorted(a for a in wf.remotes() if a not in listed)
    if unknown:
        raise WorkflowError(
            "these remote agents are not listed in Settings: " + ", ".join(unknown)
        )


def _invoke(
    home: Path, graph: Any, value: Any, config: RunnableConfig
) -> tuple[str, str | None]:
    from fathom.core.tracing import traced

    try:
        with traced(home):  # one monitored run holds every step's turn
            graph.invoke(value, {**config, "run_name": "fathom-workflow"})
    except WorkflowError as e:
        return "failed", str(e)
    except Exception as e:  # noqa: BLE001 - the run records why
        return "failed", f"{type(e).__name__}: {e}"
    state = graph.get_state(config)
    if state.interrupts:
        return "waiting", None
    if state.next:
        return "running", None
    return ("stopped" if state.values.get("stopped") else "done"), None


def _view(
    wf: Workflow, run_id: str, state: Any, status: str, started: str, input_: str,
    error: str | None, *, dry: bool,
) -> RunView:
    values = state.values if state is not None else {}
    outputs = values.get("outputs") or {}
    threads = values.get("threads") or {}
    reports = values.get("reports") or {}
    results = []
    for sid in values.get("trail") or []:
        s = wf.step(sid)
        results.append(
            {
                "step": sid,
                "kind": s.kind,
                "agent": s.agent,
                "output": outputs.get(sid, ""),
                "thread": threads.get(sid),
                "report": reports.get(sid),
            }
        )
    waiting = None
    if state is not None and state.interrupts:
        value = state.interrupts[0].value
        waiting = dict(value) if isinstance(value, dict) else {"kind": "approval"}
        waiting.setdefault("text", "")
    return RunView(
        run_id=run_id,
        workflow=wf.name,
        status=status,
        started=started,
        input=input_,
        results=results,
        waiting=waiting,
        error=error,
        dry=dry,
        diagram=wf.mermaid(),
    )


def start(
    home: Path,
    session: Any,
    name: str,
    input_text: str = "",
    *,
    dry: bool = False,
    schedule: str | None = None,
) -> RunView:
    """Start a run of the workflow ``name``. A dry run goes through every
    step at once (nothing goes out, approval stops don't wait) and keeps no
    record. ``schedule`` is the schedule that started it, if one did."""
    from fathom.core import workflow_versions

    input_text = _text(input_text, "the input", MAX_INPUT)
    wf, version = (load(home, name), None) if dry else workflow_versions.load(home, name)
    _check_agents(home, wf)
    started = datetime.now().isoformat(timespec="seconds")
    if dry:
        from langgraph.checkpoint.memory import InMemorySaver

        run_id = new_run_id(name)
        graph = build_graph(wf, DryRunner(session), run_id, dry=True, checkpointer=InMemorySaver())
        config: RunnableConfig = {"configurable": {"thread_id": run_id}}
        status, error = _invoke(home, graph, {"input": input_text}, config)
        return _view(wf, run_id, graph.get_state(config), status, started, input_text, error, dry=True)
    run_id = new_run_id(name)
    with _db_lock, _db(home) as conn:
        conn.execute(
            "INSERT INTO runs (run_id, workflow, definition, input, started, updated,"
            " status, error, version, schedule) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run_id, name, json.dumps(wf.to_json()), input_text, started, started,
                "running", None, version, schedule,
            ),
        )
        conn.commit()
    return _go(home, session, run_id, {"input": input_text})


def _row(home: Path, run_id: str) -> tuple:
    with _db_lock, _db(home) as conn:
        row = conn.execute(
            "SELECT workflow, definition, input, started, status, error, version, schedule FROM runs "
            "WHERE run_id = ?",
            (run_id,),
        ).fetchone()
    if row is None:
        raise WorkflowError(f"no run {run_id!r}")
    return row


def _definition(name: str, definition: str) -> Workflow:
    # The run keeps the workflow as it was when it started: editing the file
    # does not change a run that waits.
    return parse(from_screen(json.loads(definition)), name)


def _go(home: Path, session: Any, run_id: str, value: Any) -> RunView:
    from langgraph.checkpoint.sqlite import SqliteSaver

    name, definition, input_text, started, _status, _error, version, schedule = _row(home, run_id)
    wf = _definition(name, definition)
    with _db(home) as conn:
        saver = SqliteSaver(conn)
        graph = build_graph(wf, SessionRunner(session), run_id, dry=False, checkpointer=saver)
        config: RunnableConfig = {"configurable": {"thread_id": run_id}}
        status, error = _invoke(home, graph, value, config)
        state = graph.get_state(config)
        conn.execute(
            "UPDATE runs SET status = ?, error = ?, updated = ? WHERE run_id = ?",
            (status, error, datetime.now().isoformat(timespec="seconds"), run_id),
        )
        conn.commit()
    out = _view(wf, run_id, state, status, started, input_text, error, dry=False)
    out.version, out.schedule = version, schedule
    return out


def resume(home: Path, session: Any, run_id: str, decision: str = "continue") -> RunView:
    """Go on with a run that waits (or failed). ``decision`` answers an
    approval stop: ``continue`` or ``stop``. A run waiting on a tool's
    question goes on once that question is answered in Approvals."""
    from langgraph.types import Command

    if decision not in ("continue", "stop"):
        raise WorkflowError("say continue or stop")
    current = view(home, session, run_id)
    status = current.status
    if status == "running":
        if not _stale(home, run_id):
            raise WorkflowError(
                "this run is going on now; if Fathom stopped while it ran, try "
                "again in half an hour"
            )
        # Its process went away: go on from the last checkpoint.
        status = "waiting" if current.waiting else "failed"
    if status == "waiting" and current.waiting:
        if current.waiting.get("kind") == "tool":
            thread = current.waiting.get("thread")
            if decision == "stop":
                return _mark_stopped(home, session, run_id)
            if thread and session.pending(thread) is not None:
                raise WorkflowError(
                    "a tool in this step is still waiting for you: answer it in "
                    "Approvals, then press Continue"
                )
        _claim(home, run_id, current.status)
        return _go(home, session, run_id, Command(resume={"decision": decision}))
    if status == "failed":
        if decision == "stop":
            return _mark_stopped(home, session, run_id)
        _claim(home, run_id, current.status)
        return _go(home, session, run_id, None)
    raise WorkflowError(f"this run is {status}: there is nothing to go on with")


def _stale(home: Path, run_id: str) -> bool:
    with _db_lock, _db(home) as conn:
        row = conn.execute("SELECT updated FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    try:
        then = datetime.fromisoformat(row[0])
    except (TypeError, ValueError):
        return True
    return (datetime.now() - then).total_seconds() > STALE_RUNNING_S


def _claim(home: Path, run_id: str, expected: str) -> None:
    """Mark the run as going on, so a second Continue (another window, the
    CLI) is refused instead of running the same steps twice."""
    with _db_lock, _db(home) as conn:
        changed = conn.execute(
            "UPDATE runs SET status = 'running', updated = ? WHERE run_id = ? AND status = ?",
            (datetime.now().isoformat(timespec="seconds"), run_id, expected),
        ).rowcount
        conn.commit()
    if not changed:
        raise WorkflowError("this run was just continued elsewhere; reload it")


def _mark_stopped(home: Path, session: Any, run_id: str) -> RunView:
    with _db_lock, _db(home) as conn:
        conn.execute(
            "UPDATE runs SET status = 'stopped', error = NULL, updated = ? WHERE run_id = ?",
            (datetime.now().isoformat(timespec="seconds"), run_id),
        )
        conn.commit()
    out = view(home, session, run_id)
    out.waiting = None
    return out


def view(home: Path, session: Any, run_id: str) -> RunView:
    from langgraph.checkpoint.sqlite import SqliteSaver

    name, definition, input_text, started, status, error, version, schedule = _row(home, run_id)
    wf = _definition(name, definition)
    with _db(home) as conn:
        graph = build_graph(
            wf, SessionRunner(session), run_id, dry=False, checkpointer=SqliteSaver(conn)
        )
        state = graph.get_state({"configurable": {"thread_id": run_id}})
    out = _view(wf, run_id, state, status, started, input_text, error, dry=False)
    out.version, out.schedule = version, schedule
    if status == "stopped":
        out.waiting = None
    return out


def runs(home: Path, limit: int = MAX_RUNS_LISTED) -> list[dict[str, Any]]:
    """The latest runs, newest first: id, workflow, status, when."""
    path = Path(home) / RUNS_DB
    if not path.exists():
        return []
    with _db_lock, _db(home) as conn:
        rows = conn.execute(
            "SELECT run_id, workflow, status, started, updated, input, error, version, schedule FROM runs "
            "ORDER BY started DESC, rowid DESC LIMIT ?",
            (max(1, min(limit, 500)),),
        ).fetchall()
    return [
        {
            "run_id": r[0],
            "workflow": r[1],
            "status": r[2],
            "started": r[3],
            "updated": r[4],
            "input": r[5],
            "error": r[6],
            "version": r[7],
            "schedule": r[8],
        }
        for r in rows
    ]


def last_scheduled(home: Path) -> dict[str, dict[str, Any]]:
    """The latest run each schedule started: id, status and when."""
    if not (Path(home) / RUNS_DB).exists():
        return {}
    with _db_lock, _db(home) as conn:
        rows = conn.execute(
            "SELECT schedule, run_id, status, started FROM runs"
            " WHERE schedule IS NOT NULL ORDER BY started, rowid"
        ).fetchall()
    return {r[0]: {"run_id": r[1], "status": r[2], "started": r[3]} for r in rows}


def waiting_count(home: Path) -> int:
    path = Path(home) / RUNS_DB
    if not path.exists():
        return 0
    with _db_lock, _db(home) as conn:
        return conn.execute("SELECT COUNT(*) FROM runs WHERE status = 'waiting'").fetchone()[0]


def is_workflow_thread(thread_id: str | None) -> bool:
    return bool(thread_id) and str(thread_id).startswith(RUN_PREFIX)


EXAMPLE = """\
description: Turn a meeting's notes into a status update, checked before it goes out
input: Which meeting?
steps:
  - id: gather
    prompt: Read the notes of {{input}} and list the decisions, risks and to-dos.
  - id: route
    branch:
      - contains: blocked
        go: escalate
    otherwise: draft
  - id: escalate
    prompt: Write a short note to the owner about what is blocked and why.
    next: end
  - id: draft
    prompt: Draft a status update for the team from this list.
  - id: check
    approval: Read the draft before it is filed.
  - id: file
    prompt: File the draft as a note on the initiative's page.
"""
