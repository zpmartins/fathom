"""Remote agents over A2A (F-042): hand a task to a trusted agent elsewhere.

The owner lists each remote agent in ``<home>/remote_agents.json`` (Settings
→ Agents → Remote agents, or ``fathom remote-agents``): a name, the address
of its Agent Card, an optional secret holding its bearer token, and the usual
**Run / Ask me / Block** setting. Unset asks, as every MCP tool does.

Fathom only calls out (ADR-0017: nothing listens for remote agents). A call
sends one text message with A2A ``SendMessage`` (JSON-RPC, protocol 1.0, or
``message/send`` for agents that only speak 0.3) and waits for the answer.
What comes back is outside content: the conversation is marked (F-044), so
anything that sends or changes things outside the vault asks afterwards.

Agents reach remote agents through one tool, ``ask_remote_agent``, bound to
Fathom's main agent when any remote agent is listed. Its source is
``remote:<name>``, so the approval middleware applies that agent's setting.
Workflows (F-043) can also have a remote step.

In dummy mode nothing goes on the network: a placeholder answers.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

FILE = "remote_agents.json"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
SECRET_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
CARD_PATH = "/.well-known/agent-card.json"
PERMISSIONS = ("run", "ask", "block")
TIMEOUT_S = 120.0
MAX_MESSAGE = 8000
MAX_REPLY = 20000
MAX_BODY = 2_000_000  # bytes read from a card or an answer
MAX_AGENTS = 20
TOOL_NAME = "ask_remote_agent"
SOURCE_PREFIX = "remote:"
VERSIONS = ("1.0", "0.3")

_lock = threading.Lock()


class RemoteAgentError(ValueError):
    """A remote agent that can't be listed or reached, in plain words."""


@dataclass
class RemoteAgent:
    name: str
    url: str  # the Agent Card's address, or the agent's base address
    description: str = ""
    token: str | None = None  # name of the secret with its bearer token
    permission: str | None = None  # run | ask | block; None asks
    # From the Agent Card, after a check:
    card_name: str = ""
    card_description: str = ""
    skills: list[str] = field(default_factory=list)
    endpoint: str = ""
    version: str = ""
    checked: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "url": self.url,
            "description": self.description,
            "token": self.token,
            "permission": self.permission,
            "card_name": self.card_name,
            "card_description": self.card_description,
            "skills": list(self.skills),
            "endpoint": self.endpoint,
            "version": self.version,
            "checked": self.checked,
        }


# -- the list ------------------------------------------------------------------


def _path(home: Path) -> Path:
    return Path(home) / FILE


def load(home: Path) -> dict[str, RemoteAgent]:
    path = _path(home)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RemoteAgentError(f"{FILE} can't be read: {e}") from None
    out: dict[str, RemoteAgent] = {}
    for name, item in (data.get("agents") or {}).items():
        if not isinstance(item, dict) or not NAME_RE.match(str(name)):
            continue
        fields: dict[str, Any] = {
            k: item.get(k) for k in RemoteAgent.__dataclass_fields__ if k in item
        }
        fields["name"] = name
        fields["skills"] = [str(s) for s in fields.get("skills") or []]
        for key in ("description", "card_name", "card_description", "endpoint", "version"):
            fields[key] = str(fields.get(key) or "")
        agent = RemoteAgent(**fields)
        if agent.permission not in PERMISSIONS:
            agent.permission = None
        out[name] = agent
    return out


def _save(home: Path, agents: dict[str, RemoteAgent]) -> None:
    path = _path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"agents": {n: {k: v for k, v in a.to_json().items() if k != "name"} for n, a in sorted(agents.items())}}
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def check_url(url: str) -> str:
    """The address, if it may be used: https, or http to this machine only."""
    url = (url or "").strip()
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise RemoteAgentError("the address must start with https://")
    if parts.username or parts.password:
        raise RemoteAgentError("put the token in a secret, not in the address")
    if parts.scheme == "http" and not _is_local(parts.hostname):
        raise RemoteAgentError(
            "a remote agent on another machine must use https:// (http only for this machine)"
        )
    return url


def _is_local(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def add(
    home: Path,
    name: str,
    url: str,
    *,
    description: str = "",
    token: str | None = None,
    permission: str | None = None,
    replace: bool = False,
) -> RemoteAgent:
    if not NAME_RE.match(name or ""):
        raise RemoteAgentError("a name uses small letters, digits and dashes (at most 40)")
    url = check_url(url)
    token = (token or "").strip() or None
    if token is not None and not SECRET_RE.match(token):
        raise RemoteAgentError("the token is the NAME of a secret, like PARTNER_AGENT_TOKEN")
    if permission not in (None, *PERMISSIONS):
        raise RemoteAgentError("the setting is run, ask or block")
    description = (description or "").strip()[:400]
    with _lock:
        agents = load(home)
        old = agents.get(name)
        if old is not None and not replace:
            raise RemoteAgentError(f"a remote agent named {name!r} is already listed")
        if old is None and len(agents) >= MAX_AGENTS:
            raise RemoteAgentError(f"at most {MAX_AGENTS} remote agents")
        agent = RemoteAgent(name=name, url=url, description=description, token=token, permission=permission)
        if old is not None and old.url == url:  # keep what its card said
            agent.card_name, agent.card_description = old.card_name, old.card_description
            agent.skills, agent.endpoint = old.skills, old.endpoint
            agent.version, agent.checked = old.version, old.checked
        agents[name] = agent
        _save(home, agents)
    return agent


def remove(home: Path, name: str) -> None:
    with _lock:
        agents = load(home)
        if name not in agents:
            raise RemoteAgentError(f"no remote agent named {name!r}")
        del agents[name]
        _save(home, agents)


def set_permission(home: Path, name: str, permission: str | None) -> RemoteAgent:
    if permission not in (None, *PERMISSIONS):
        raise RemoteAgentError("the setting is run, ask or block")
    with _lock:
        agents = load(home)
        if name not in agents:
            raise RemoteAgentError(f"no remote agent named {name!r}")
        agents[name].permission = permission
        _save(home, agents)
        return agents[name]


def get(home: Path, name: str) -> RemoteAgent:
    agent = load(home).get(name)
    if agent is None:
        raise RemoteAgentError(f"no remote agent named {name!r}")
    return agent


# -- the decision ------------------------------------------------------------------

_DECISION = {"run": "allow", "ask": "ask", "block": "deny"}


def decision(home: Path, name: str) -> tuple[str | None, str]:
    """``(allow|ask|deny|None, reason)`` from the owner's setting; None when
    unset (it asks) or the agent is not listed (it is blocked)."""
    try:
        agent = load(home).get(name)
    except RemoteAgentError as e:
        return "deny", f"remote agents: {e}"
    if agent is None:
        return "deny", f"remote agent {name!r} is not listed in Settings"
    if agent.permission is None:
        return None, f"remote agent {name} has no setting yet: it asks"
    return _DECISION[agent.permission], f"remote agent {name}: set to {agent.permission}"


def combine(home: Path, decision_: str, rule: str | None, reason: str, source: str) -> tuple[str, str | None, str]:
    """The approval decision for a call to a remote agent: the policy's deny
    stands; otherwise the agent's own setting decides, and unset asks."""
    if not source.startswith(SOURCE_PREFIX) or decision_ == "deny":
        return decision_, rule, reason
    perm, why = decision(home, source.removeprefix(SOURCE_PREFIX))
    if perm is None:
        return "ask", "remote agent setting: not set", why
    return perm, f"remote agent setting: {perm}", why


# -- talking to it (A2A) ---------------------------------------------------------------


@dataclass
class Reply:
    agent: str
    text: str
    state: str  # completed | input-required | auth-required | failed | rejected | canceled | working
    task_id: str | None = None
    context_id: str | None = None

    @property
    def ok(self) -> bool:
        return self.state == "completed"

    def summary(self) -> str:
        """What the calling agent or the workflow sees."""
        if self.state == "completed":
            return self.text or "(the remote agent answered with no text)"
        if self.state in ("input-required", "auth-required"):
            what = "needs more from you" if self.state == "input-required" else "needs a sign-in"
            return f"The remote agent {self.agent} {what}: {self.text}".strip()
        return f"The remote agent {self.agent} did not finish ({self.state}): {self.text}".strip()


def _client(transport: Any = None, timeout: float = TIMEOUT_S):
    import httpx

    return httpx.Client(
        timeout=httpx.Timeout(timeout, connect=15.0),
        follow_redirects=False,  # a redirect could lead anywhere: refuse it
        transport=transport,
        headers={"User-Agent": "fathom-a2a-client"},
    )


def _read_json(resp: Any) -> Any:
    if resp.is_redirect:
        raise RemoteAgentError(f"the agent answered with a redirect ({resp.status_code}); give its final address")
    if resp.status_code >= 400:
        raise RemoteAgentError(f"the agent answered HTTP {resp.status_code}")
    body = resp.content
    if len(body) > MAX_BODY:
        raise RemoteAgentError("the agent's answer is too large")
    try:
        return json.loads(body)
    except ValueError:
        raise RemoteAgentError("the agent's answer is not JSON") from None


def card_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.path.endswith(".json"):
        return url
    return urljoin(url if url.endswith("/") else url + "/", CARD_PATH.lstrip("/"))


def _pick_interface(card: dict[str, Any]) -> tuple[str, str]:
    """``(endpoint, version)`` for JSON-RPC from an Agent Card (1.0
    ``supportedInterfaces``, else the 0.3 top-level ``url``)."""
    for item in card.get("supportedInterfaces") or []:
        if not isinstance(item, dict):
            continue
        binding = str(item.get("protocolBinding") or "").upper()
        version = str(item.get("protocolVersion") or "1.0")
        if binding in ("JSONRPC", "JSON-RPC") and version.split(".")[0] == "1" and item.get("url"):
            return str(item["url"]), "1.0"
    if card.get("url") and str(card.get("preferredTransport") or "JSONRPC").upper() in ("JSONRPC", "JSON-RPC"):
        return str(card["url"]), "0.3"
    raise RemoteAgentError("its Agent Card offers no JSON-RPC address Fathom can use")


def check(home: Path, name: str, *, transport: Any = None) -> RemoteAgent:
    """Read the agent's Agent Card and remember its name, skills and address."""
    from fathom.core import dummy

    agent = get(home, name)
    if dummy.enabled():
        card = {
            "name": f"{name} (dummy)",
            "description": "A placeholder: dummy mode reaches no remote agent.",
            "skills": [{"name": "answer"}],
            "supportedInterfaces": [
                {"url": agent.url, "protocolBinding": "JSONRPC", "protocolVersion": "1.0"}
            ],
        }
    else:
        with _client(transport, timeout=30.0) as c:
            card = _read_json(c.get(card_url(agent.url), headers=_auth(home, agent)))
    if not isinstance(card, dict):
        raise RemoteAgentError("its Agent Card is not a JSON object")
    endpoint, version = _pick_interface(card)
    check_url(endpoint)
    if urlsplit(endpoint).netloc.lower() != urlsplit(agent.url).netloc.lower():
        # Its token must not go to an address the card alone names.
        raise RemoteAgentError(
            f"its Agent Card points to another address ({urlsplit(endpoint).netloc}); "
            "list the agent by that address instead"
        )
    with _lock:
        agents = load(home)
        current = agents.get(name)
        if current is None:
            raise RemoteAgentError(f"no remote agent named {name!r}")
        current.card_name = str(card.get("name") or "")[:200]
        current.card_description = str(card.get("description") or "")[:1000]
        current.skills = [
            str(s.get("name") or s.get("id") or "")[:100]
            for s in (card.get("skills") or [])
            if isinstance(s, dict)
        ][:30]
        current.endpoint = endpoint
        current.version = version
        current.checked = datetime.now().isoformat(timespec="seconds")
        _save(home, agents)
        return current


def _auth(home: Path, agent: RemoteAgent) -> dict[str, str]:
    if not agent.token:
        return {}
    from fathom.core.secrets import Secrets

    value = Secrets(home).get(agent.token)
    if not value:
        raise RemoteAgentError(f"the secret {agent.token} is not set (fathom secret set {agent.token})")
    return {"Authorization": f"Bearer {value}"}


_STATE = {
    "TASK_STATE_COMPLETED": "completed",
    "TASK_STATE_FAILED": "failed",
    "TASK_STATE_CANCELED": "canceled",
    "TASK_STATE_CANCELLED": "canceled",
    "TASK_STATE_REJECTED": "rejected",
    "TASK_STATE_INPUT_REQUIRED": "input-required",
    "TASK_STATE_AUTH_REQUIRED": "auth-required",
    "TASK_STATE_WORKING": "working",
    "TASK_STATE_SUBMITTED": "working",
}


def _state(value: Any) -> str:
    s = str(value or "")
    if s in _STATE:
        return _STATE[s]
    s = s.lower().replace("_", "-")
    return {"cancelled": "canceled", "submitted": "working"}.get(s, s or "completed")


def _texts(parts: Any) -> str:
    out = []
    for p in parts or []:
        if isinstance(p, dict):
            if isinstance(p.get("text"), str):
                out.append(p["text"])
            elif p.get("kind") == "data" or "data" in p:
                out.append(json.dumps(p.get("data"), ensure_ascii=False)[:2000])
    return "\n".join(t for t in out if t)


def parse_reply(name: str, result: Any) -> Reply:
    """A ``SendMessage`` result (1.0: ``{task}`` or ``{message}``; 0.3: the
    Task or Message itself with ``kind``) as a Reply."""
    if not isinstance(result, dict):
        raise RemoteAgentError("the agent's answer has no result")
    if "task" in result and isinstance(result["task"], dict):
        result, kind = result["task"], "task"
    elif "message" in result and isinstance(result["message"], dict):
        result, kind = result["message"], "message"
    else:
        kind = result.get("kind") or ("task" if "status" in result else "message")
    if kind == "message":
        return Reply(name, _cut(_texts(result.get("parts"))), "completed",
                     result.get("taskId"), result.get("contextId"))
    status = result.get("status") or {}
    state = _state(status.get("state"))
    texts = [_texts(a.get("parts")) for a in result.get("artifacts") or [] if isinstance(a, dict)]
    status_text = _texts((status.get("message") or {}).get("parts"))
    text = "\n\n".join(t for t in texts if t) if state == "completed" else ""
    if not text:
        text = status_text
    return Reply(name, _cut(text), state, result.get("id"), result.get("contextId"))


def _cut(text: str) -> str:
    return text if len(text) <= MAX_REPLY else text[:MAX_REPLY] + "\n[cut: the answer was longer]"


def request_body(text: str, version: str) -> dict[str, Any]:
    msg_id = str(uuid.uuid4())
    if version == "0.3":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "method": "message/send",
            "params": {
                "message": {
                    "kind": "message",
                    "role": "user",
                    "messageId": msg_id,
                    "parts": [{"kind": "text", "text": text}],
                },
                "configuration": {"blocking": True, "acceptedOutputModes": ["text/plain"]},
            },
        }
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "method": "SendMessage",
        "params": {
            "message": {"role": "ROLE_USER", "messageId": msg_id, "parts": [{"text": text}]},
            "configuration": {"acceptedOutputModes": ["text/plain"]},
        },
    }


def send(home: Path, name: str, text: str, *, transport: Any = None) -> Reply:
    """Send one message to a listed remote agent and wait for its answer.
    The caller has already applied the owner's setting."""
    from fathom.core import dummy

    text = (text or "").strip()
    if not text:
        raise RemoteAgentError("the message is empty")
    if len(text) > MAX_MESSAGE:
        raise RemoteAgentError(f"the message is longer than {MAX_MESSAGE} characters")
    agent = get(home, name)
    if dummy.enabled():
        return Reply(name, f"(dummy) The remote agent {name} would get: {text[:300]}", "completed")
    if not agent.endpoint:
        agent = check(home, name, transport=transport)
    endpoint = check_url(agent.endpoint)
    version = agent.version if agent.version in VERSIONS else "1.0"
    headers = {"Content-Type": "application/json", "A2A-Version": version, **_auth(home, agent)}
    with _client(transport) as c:
        data = _read_json(c.post(endpoint, json=request_body(text, version), headers=headers))
    if not isinstance(data, dict):
        raise RemoteAgentError("the agent's answer is not a JSON-RPC reply")
    if data.get("error"):
        err = data["error"]
        msg = err.get("message") if isinstance(err, dict) else str(err)
        raise RemoteAgentError(f"the agent refused: {str(msg)[:300]}")
    return parse_reply(name, data.get("result"))


# -- the tool for Fathom's agents ---------------------------------------------------------


def listed_names(home: Path) -> list[str]:
    try:
        return sorted(load(home))
    except RemoteAgentError:
        return []


def make_tool(home: Path):
    """``ask_remote_agent`` for Fathom's main agent, or None with no remote
    agent listed. The list is read again at each call."""
    from langchain_core.tools import StructuredTool

    agents = load(home) if _path(home).is_file() else {}
    if not agents:
        return None
    lines = []
    for a in agents.values():
        about = a.description or a.card_description or a.card_name
        lines.append(f"- {a.name}: {about}".rstrip(": "))

    def ask_remote_agent(agent: str, message: str) -> str:
        try:
            reply = send(home, agent, message)
        except RemoteAgentError as e:
            return f"Error: remote agent {agent}: {e}"
        except Exception as e:  # noqa: BLE001 - a network failure is an answer
            return f"Error: remote agent {agent} could not be reached ({type(e).__name__})"
        return reply.summary()

    return StructuredTool.from_function(
        ask_remote_agent,
        name=TOOL_NAME,
        description=(
            "Send a task to a trusted remote agent (A2A) and get its answer. "
            "The answer is outside content. Listed agents:\n" + "\n".join(lines)
        ),
    )


def tool_context(name: str, args: dict):
    """The call's context: source ``remote:<agent>`` (the owner's setting
    for that agent decides)."""
    from fathom.core.approval_middleware import CallContext

    agent = args.get("agent") if isinstance(args, dict) else None
    agent = agent if isinstance(agent, str) and NAME_RE.match(agent) else "unknown"
    return CallContext(source=f"{SOURCE_PREFIX}{agent}")
