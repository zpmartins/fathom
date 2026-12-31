"""Building a workflow by chat (F-043).

The owner says in words what a workflow should do; one call to the default
model answers with a definition, or with a question when it needs to know
more. No tools, no vault, no agent turn: the model sees the conversation, the
definition on the screen, the names and descriptions of the owner's agents
and the workflow's schedules. Its answer is checked like any other definition
(:func:`fathom.core.workflows.parse`, and that the agents exist); one that
fails goes back to the model once with the reason. Nothing is saved here: the
page shows the proposal and asks before it replaces what is being edited, and
the owner still presses Save.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from fathom.core import workflow_schedules, workflow_versions
from fathom.core import workflows as wfm
from fathom.core.config import load_config

MAX_MESSAGE = 4000
MAX_TURNS = 20  # earlier messages the model sees
NOTHING = "The model gave no answer. Try saying it another way."

_INSTRUCTIONS = """You help the owner of Fathom, a personal knowledge assistant, build one \
workflow: a chain of steps where one agent's reply feeds the next. Answer with ONE JSON \
object and nothing else:

{"reply": "...", "workflow": {...} or null, "name": "..." or null, "schedule": {...} or null}

reply: one to three plain sentences to the owner, in the owner's language: what the \
workflow does or what you changed, and any assumption you made. Don't ask whether to use \
it: the page asks that.
workflow: the whole workflow, never only the changed part. Use null only when you can't \
make a sensible one without an answer; then ask one short question in reply. Prefer a \
workflow with a stated assumption over a question.
name: for a new workflow, a short name of small letters, digits and dashes (at most 40).
schedule: only when the owner asks for it to run by itself: {"schedule": a five-field cron \
string (weekday 0 is Sunday), "input": what each run starts with, or ""}. Otherwise null.

A workflow is {"description": one sentence, "input": what the owner is asked for when they \
press Run (such as "Which meeting?"), or "" when it needs nothing, "steps": [...]}, with at \
most %(steps)d steps. Each step has an "id" (small letters, digits and _, starting with a \
letter, at most 30, not input, start or end) and is exactly one of:
- an agent step: "prompt" (the request, clear on its own), and "agent" when one of the \
agents below fits; without it Fathom itself does it. Fathom can read and write the \
owner's wiki and has their tools.
- an approval stop: "approval", the question the owner answers with go on or stop. Put one \
before a step that sends, publishes or changes something others see.
- a branch: "branch", a list of at most %(rules)d {"contains": words, "go": step id}, and \
"otherwise": step id. It looks for the words in the reply of the step before it, so tell \
that step to use exactly those words. A branch can't be the first step.
- a remote agent step: "remote", one of the remote agents below, and "prompt".
"next" (a step id, or "end") sends an agent step or an approval stop somewhere other than \
the step below it. Every step goes only to a step BELOW it, or to "end": no loops.
In a prompt, {{input}} is the run's input and {{step_id}} the reply of an earlier agent \
step. With no step named, a step gets the reply of the step before it.

Keep the ids and the wording of steps the owner did not ask to change. Use only agents \
from these lists.

Agents:
%(agents)s

Remote agents:
%(remotes)s
"""


def _catalogue(home: Path) -> tuple[str, str]:
    from fathom.core import remote_agents
    from fathom.core.settings import list_agents

    agents = [
        f"- {a['name']}: {' '.join(str(a.get('description') or '').split())[:300]}"
        for a in list_agents(home)["agents"]
        if a.get("enabled", True)
    ]
    remotes = [f"- {n}" for n in remote_agents.listed_names(home)]
    return "\n".join(agents) or "(none)", "\n".join(remotes) or "(none)"


def _as_file(data: Any) -> Any:
    """A definition from the page in the shape the model is told about; one
    that is half drawn may stay as it is."""
    try:
        return wfm.from_screen(data)
    except wfm.WorkflowError:
        return data


def _situation(home: Path, name: str | None, current: Any) -> str:
    out = "On the owner's screen now:\n" + json.dumps(_as_file(current), ensure_ascii=False)
    if name:
        mine = [s for s in workflow_schedules.listing(home) if s["workflow"] == name]
        timed = [{"schedule": s["schedule"], "input": s["input"]} for s in mine]
        out += f"\nIt is saved as {name!r}. Its schedules: {json.dumps(timed, ensure_ascii=False)}"
    return out


def _messages(home: Path, messages: list[dict[str, Any]], current: Any, name: str | None) -> list:
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

    agents, remotes = _catalogue(home)
    system = _INSTRUCTIONS % {
        "steps": wfm.MAX_STEPS, "rules": wfm.MAX_RULES, "agents": agents, "remotes": remotes,
    }
    out: list[Any] = [SystemMessage(system)]
    kept = messages[-MAX_TURNS:]
    while kept and kept[0]["role"] != "user":  # a conversation starts with the owner
        kept = kept[1:]
    for i, m in enumerate(kept):
        text = str(m["text"])
        if m["role"] == "user":
            if i == len(kept) - 1:
                text = f"{_situation(home, name, current)}\n\nThe owner says:\n{text}"
            out.append(HumanMessage(text))
        else:
            said = {"reply": text, "workflow": _as_file(m.get("workflow"))}
            out.append(AIMessage(json.dumps(said, ensure_ascii=False)))
    return out


def _text_of(content: Any) -> str:
    if isinstance(content, list):
        return "".join(
            c.get("text", "") if isinstance(c, dict) else str(c) for c in content
        )
    return str(content or "")


def _checked(home: Path, data: dict[str, Any]) -> wfm.Workflow | None:
    if data.get("workflow") is None:
        return None
    wf = wfm.parse(wfm.from_screen(data["workflow"]), "proposal")
    wfm._check_agents(home, wf)
    return wf


def _schedule(home: Path, raw: Any, name: str | None) -> dict[str, str] | None:
    """The schedule asked for, or None when it is not valid or is there already."""
    if not isinstance(raw, dict):
        return None
    try:
        cron, text = workflow_schedules.check(raw.get("schedule"), raw.get("input"))
    except wfm.WorkflowError:
        return None
    for s in workflow_schedules.listing(home) if name else []:
        if (s["workflow"], s["schedule"], s["input"]) == (name, cron, text):
            return None
    return {"schedule": cron, "input": text}


def _free(home: Path, name: str) -> str | None:
    """``name``, or with a number behind it when a workflow has it already."""
    for candidate in (name, *(f"{name[:37]}-{n}" for n in range(2, 100))):
        if not workflow_schedules._exists(home, candidate):
            return candidate
    return None


def _changes(current: Any, wf: wfm.Workflow) -> list[str]:
    try:
        old = wfm.parse(wfm.from_screen(current), "current")
    except wfm.WorkflowError:  # half drawn: there is nothing to compare with
        return []
    return workflow_versions.changes(old, wf)


def propose(
    home: Path, messages: list[dict[str, Any]], current: Any, name: str | None = None
) -> dict[str, Any]:
    """One answer to the conversation: ``reply``, and a checked ``workflow``
    (or None) with its ``diagram``, its ``changes`` from ``current``, and the
    ``schedule`` and ``name`` it suggests. ``problem`` says why a definition
    the model gave can't be used. ``name`` is the saved workflow being edited."""
    from langchain_core.messages import AIMessage, HumanMessage

    from fathom.core import dummy
    from fathom.core.agent_kit import _json_in
    from fathom.core.models import chat_model_for
    from fathom.core.secrets import Secrets
    from fathom.core.tracing import traced

    home = Path(home)
    if not messages or messages[-1]["role"] != "user" or not messages[-1]["text"].strip():
        raise wfm.WorkflowError("say what the workflow should do")
    asked = _messages(home, messages, current, name)
    if dummy.enabled():
        return _answer(home, _DUMMY, wfm.parse(_DUMMY["workflow"], "proposal"), None, current, name)
    cfg = load_config(home)
    model = chat_model_for(cfg, cfg.orchestrator.model, Secrets(home), home)
    data: dict[str, Any] = {}
    wf: wfm.Workflow | None = None
    problem: str | None = None
    for attempt in range(2):
        with traced(home):
            answer = _text_of(model.invoke(asked).content).strip()
        problem = None
        try:
            data = _json_in(answer)
            wf = _checked(home, data)
            break
        except wfm.WorkflowError as e:
            problem = str(e)
        except ValueError:
            if "{" not in answer:  # plain words: a question or a remark
                data = {"reply": answer}
                break
            data, problem = {}, "the answer was not valid JSON"
        if attempt == 0:
            asked = [
                *asked,
                AIMessage(answer),
                HumanMessage(
                    f"That can't be used: {problem}. Answer again with the whole "
                    "corrected JSON object."
                ),
            ]
    return _answer(home, data, wf, problem, current, name)


# What the chat answers in dummy mode, where no model is called.
_DUMMY: dict[str, Any] = {
    "reply": "Dummy mode: no model is called, so this is the example workflow.",
    "workflow": yaml.safe_load(wfm.EXAMPLE),
    "name": "status-update",
}


def _answer(
    home: Path,
    data: dict[str, Any],
    wf: wfm.Workflow | None,
    problem: str | None,
    current: Any,
    name: str | None,
) -> dict[str, Any]:
    reply = str(data.get("reply") or "").strip()[:MAX_MESSAGE]
    out: dict[str, Any] = {
        "reply": reply or ("Here is a workflow." if wf else NOTHING),
        "workflow": None,
        "diagram": "",
        "changes": [],
        "schedule": None,
        "name": None,
        "problem": problem,
    }
    if wf is None:
        return out
    suggested = data.get("name")
    if name is None and isinstance(suggested, str) and wfm.NAME_RE.match(suggested):
        out["name"] = _free(home, suggested)
    out["workflow"] = {k: v for k, v in wf.to_json().items() if k != "name"}
    out["diagram"] = wf.mermaid()
    out["changes"] = _changes(current, wf)
    out["schedule"] = _schedule(home, data.get("schedule"), name)
    return out
