"""Dummy mode: run Fathom with no model and no MCP server.

Turned on by ``FATHOM_DUMMY=1`` in the environment, or ``fathom --dummy
<command>`` / ``fathom serve --dummy`` (which set it, so child processes
follow). While it is on:

- every chat model is :class:`DummyChatModel`, which answers with a
  placeholder and never touches the network; it costs nothing and is not
  metered;
- search embeddings are :class:`DummyEmbeddings` (a hash of the words, no
  network), so search and reindexing work;
- ``config.yaml`` needs no model profile, and no key is needed;
- MCP servers are never started: each reports "dummy mode" instead.

Everything else (the vault, approvals, routines, the web UI, the scheduler)
runs as usual, so the screens and flows can be tried before a model or an
integration is set up. To try a tool and its approval prompt, write a line
``call <tool> {"arg": "value"}`` in a message: the dummy model asks for that
tool call, exactly as a real model would.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import uuid
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

ENV = "FATHOM_DUMMY"
NOTE = "Dummy mode: no model is called and no MCP server is started."
_CALL = re.compile(r"^\s*call\s+([A-Za-z0-9_.:-]+)\s*(\{.*\})?\s*$", re.MULTILINE)
_DIM = 64


def enabled() -> bool:
    return os.environ.get(ENV, "").strip().lower() in ("1", "true", "yes", "on")


def turn_on() -> None:
    os.environ[ENV] = "1"


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            c.get("text", "") if isinstance(c, dict) else str(c) for c in content
        )
    return str(content)


def _short(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


class DummyChatModel(BaseChatModel):
    """A stand-in for a chat model: a placeholder reply, or the tool call a
    ``call <tool> {json}`` line asks for. No network, no cost."""

    tool_names: list[str] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "fathom-dummy"

    def bind_tools(self, tools: Any, **kwargs: Any) -> DummyChatModel:  # type: ignore[override]
        names = []
        for t in tools:
            name = getattr(t, "name", None)
            if name is None and isinstance(t, dict):
                name = t.get("name") or t.get("function", {}).get("name")
            if name:
                names.append(str(name))
        return self.model_copy(update={"tool_names": names})

    def _reply(self, messages: list[BaseMessage]) -> AIMessage:
        last = messages[-1] if messages else None
        if isinstance(last, ToolMessage):
            return AIMessage(
                f"(dummy) The tool {last.name or 'call'} answered: "
                f"{_short(_text(last.content), 400)}"
            )
        asked = next(
            (
                _text(m.content)
                for m in reversed(messages)
                if isinstance(m, HumanMessage)
            ),
            "",
        )
        for m in _CALL.finditer(asked):
            name, raw = m.group(1), m.group(2) or "{}"
            if name not in self.tool_names:
                continue
            try:
                args = json.loads(raw)
            except ValueError:
                return AIMessage(
                    f"(dummy) The arguments for {name} are not JSON: {raw}"
                )
            if not isinstance(args, dict):
                return AIMessage(f"(dummy) The arguments for {name} must be an object.")
            cid = f"dummy-{uuid.uuid4().hex[:12]}"
            return AIMessage("", tool_calls=[{"name": name, "args": args, "id": cid}])
        tools = ", ".join(sorted(self.tool_names)[:20]) or "none"
        more = " …" if len(self.tool_names) > 20 else ""
        return AIMessage(
            "(dummy) This is a placeholder reply: Fathom is in dummy mode, so no "
            f"model read your message (\u201c{_short(asked, 160)}\u201d). To try a tool "
            'and its approval, send a line `call <tool> {"arg": "value"}`. '
            f"Tools here: {tools}{more or '.'}"
        )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self._reply(messages))])


class DummyEmbeddings(Embeddings):
    """Words hashed into a small vector: same words, close vectors. No network."""

    def _vec(self, text: str) -> list[float]:
        vec = [0.0] * _DIM
        for word in re.findall(r"\w+", text.casefold()):
            h = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=4).digest())
            vec[h % _DIM] += 1.0
        vec[-1] += 0.01  # never all zeros
        norm = math.sqrt(sum(x * x for x in vec))
        return [x / norm for x in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)
