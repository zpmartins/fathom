"""Test doubles: a chat model that replays a fixed script of AIMessages."""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any, ClassVar

from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


class ScriptedChatModel(BaseChatModel):
    """Returns the scripted messages in order, then ``AIMessage("done")``."""

    script: list[AIMessage] = Field(default_factory=list)

    def __init__(self, script: list[AIMessage] | None = None, **kw: Any) -> None:
        super().__init__(script=list(script or []), **kw)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> ScriptedChatModel:  # type: ignore[override]
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self.script:
            msg = self.script.pop(0).model_copy(deep=True)
        else:
            msg = AIMessage("done")
        return ChatResult(generations=[ChatGeneration(message=msg)])


class KeywordEmbeddings(Embeddings):
    """Deterministic embeddings: one dimension per synonym group plus a bias."""

    GROUPS: ClassVar[list[set[str]]] = [
        {"budget", "funding", "money", "cost", "costs"},
        {"cut", "reduction", "decrease", "reduce"},
        {"hire", "hiring", "recruit", "headcount"},
        {"risk", "concern", "worry", "worried"},
        {"meeting", "call", "sync"},
        {"atlas"},
        {"ana", "silva"},
        {"joao", "costa"},
    ]

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.fail = False

    def _vec(self, text: str) -> list[float]:
        if self.fail:
            raise ConnectionError("embedding endpoint unreachable")
        words = re.findall(r"\w+", _fold(text))
        vec = [float(sum(w in g for w in words)) for g in self.GROUPS] + [0.01]
        norm = math.sqrt(sum(x * x for x in vec))
        return [x / norm for x in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


# What the owner sets for the fake MCP servers' tools (tests/mcp_servers):
# reads run, sending asks, trashing is blocked, as the shipped rules suggest.
FAKE_TOOL_SETTINGS = {
    "search_messages": "allow",
    "get_message": "allow",
    "send_message": "ask",
    "forward_message": "ask",
    "trash_message": "deny",
    "list_events": "allow",
    "get_event": "allow",
    "create_event": "ask",
}


def set_fake_tool_settings(home, servers) -> None:
    """Set the owner's per-tool settings for these fake MCP servers, by tool
    name, before they are first listed (the first listing confirms them)."""
    from fathom.core.mcp_tools import set_permissions

    for server in servers:
        set_permissions(home, server, dict(FAKE_TOOL_SETTINGS), by="test")
