"""Provider-neutral chat model factory (F-014)."""

from __future__ import annotations

import ipaddress
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from langchain.chat_models import init_chat_model
from langchain.embeddings import init_embeddings
from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.outputs import ChatGenerationChunk, ChatResult
from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from fathom.core.config import FathomConfig, ModelProfile
from fathom.core.secrets import Secrets

# Tests and the CLI inject fakes by profile name.
MODEL_OVERRIDE: Callable[[str], BaseChatModel] | None = None
EMBEDDINGS_OVERRIDE: Callable[[str], Embeddings] | None = None


# Conventional key variable per provider, used when a profile sets no
# ``api_key_env``. Other providers get no default.
DEFAULT_KEY_ENV = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}


def key_env_for(profile: ModelProfile) -> str | None:
    """The env var name holding this profile's API key (never the key itself)."""
    return profile.api_key_env or DEFAULT_KEY_ENV.get(profile.provider)


def model_key_names(cfg: FathomConfig) -> list[str]:
    """The env var names holding the configured models' API keys."""
    return sorted({n for p in cfg.models.values() if (n := key_env_for(p))})


def is_local(url: str | None) -> bool:
    """Does ``url`` point at this computer (or a ``.local`` one)?"""
    host = (urlsplit(url or "").hostname or "").strip("[]")
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host.endswith(".local")


def is_this_computer(url: str | None) -> bool:
    """As ``is_local`` without ``.local`` names, which are mostly other
    machines on the network: does text sent to ``url`` stay here?"""
    host = (urlsplit(url or "").hostname or "").strip("[]")
    return is_local(url) and not host.endswith(".local")


class ModelNotSetUp(ValueError):
    """No chat model has been chosen yet; the message says how to choose one."""


NOT_SET_UP = (
    "no chat model is set up yet: run fathom setup, or open "
    "Settings → Keys & models → Set up a model"
)


def model_problem(profile: ModelProfile | None, secrets: Secrets) -> str | None:
    """Why ``profile`` cannot answer yet: ``"missing"`` (no model chosen),
    ``"key"`` (it names a key that is not set), or None when it can be tried."""
    if profile is None or not profile.model.strip():
        return "missing"
    env = key_env_for(profile)
    if env and not secrets.is_set(env):
        if profile.provider == "openai-compatible" and is_local(profile.base_url):
            return None  # a local server needs no key
        return "key"
    return None


class UnsetChatModel(BaseChatModel):
    """Stands in until a model is chosen: everything that needs no model works
    (threads, approvals, Settings), and a turn says how to choose one."""

    message: str = NOT_SET_UP

    @property
    def _llm_type(self) -> str:
        return "fathom-unset"

    def bind_tools(self, tools: Any, **kwargs: Any) -> UnsetChatModel:  # type: ignore[override]
        return self

    def _generate(self, *args: Any, **kwargs: Any) -> ChatResult:
        raise ModelNotSetUp(self.message)


class CompatibleChatOpenAI(ChatOpenAI):
    """``ChatOpenAI`` for any OpenAI-compatible server.

    LangChain asks a custom server for no token counts while streaming, so
    calls would be missing from Usage and the monthly budget. This asks for
    them, and goes on without them on a server that refuses the option."""

    def _stream(
        self, *args: Any, stream_usage: bool | None = None, **kwargs: Any
    ) -> Iterator[ChatGenerationChunk]:
        from openai import APIStatusError

        if self._use_responses_api({**kwargs, **self.model_kwargs}):
            # that API always reports tokens, and refuses the option
            yield from super()._stream(*args, **kwargs)
            return
        if stream_usage is None:
            stream_usage = self.stream_usage is not False
        started = False
        try:
            for chunk in super()._stream(*args, stream_usage=stream_usage, **kwargs):
                started = True
                yield chunk
        except APIStatusError as exc:
            refused = exc.status_code in (400, 422) and any(
                w in str(exc) for w in ("stream_options", "include_usage")
            )
            if started or not stream_usage or not refused:
                raise
            self.stream_usage = False  # do not ask this server again
            yield from super()._stream(*args, stream_usage=False, **kwargs)


def make_chat_model(profile: ModelProfile, secrets: Secrets) -> BaseChatModel:
    if not profile.model.strip():
        return UnsetChatModel()
    env_name = key_env_for(profile)
    key = secrets.get(env_name) if env_name else None  # .env first, then env
    if profile.provider == "openai-compatible":
        return CompatibleChatOpenAI(
            base_url=profile.base_url,
            api_key=key or "none",  # pyright: ignore[reportArgumentType] (langchain accepts a plain str key)
            model=profile.model,
        )
    if profile.provider == "openai" and not key:
        # its client refuses to exist without a key, which would close every
        # screen that opens a session; a turn says what to do instead
        return UnsetChatModel(
            message=f"the model's key {env_name} is not set: run fathom secret set "
            f"{env_name}, or fathom setup to choose another model"
        )
    kwargs: dict[str, Any] = {}
    if key:
        kwargs["api_key"] = key
    if profile.base_url:
        kwargs["base_url"] = profile.base_url
    return init_chat_model(f"{profile.provider}:{profile.model}", **kwargs)


def chat_model_for(
    cfg: FathomConfig,
    profile_name: str,
    secrets: Secrets,
    home: Path | None = None,
) -> BaseChatModel:
    """The chat model of ``profile_name``; with ``home``, metered (usage,
    cost and the monthly budget: ``fathom.core.usage``)."""
    from fathom.core.usage import meter

    if MODEL_OVERRIDE is not None:
        model = MODEL_OVERRIDE(profile_name)
        if home is not None:
            model = meter(
                model, home, profile_name, cfg.models.get(profile_name), cfg.budget
            )
        return model
    from fathom.core import dummy

    if dummy.enabled():  # no model, no key, no cost (never metered)
        return dummy.DummyChatModel()
    if profile_name not in cfg.models:
        raise KeyError(
            f"unknown model profile '{profile_name}' "
            f"(known: {', '.join(sorted(cfg.models))})"
        )
    profile = cfg.models[profile_name]
    if profile.kind != "chat":
        raise ValueError(
            f"model profile '{profile_name}' has kind '{profile.kind}', not 'chat'"
        )
    model = make_chat_model(profile, secrets)
    if home is not None:
        model = meter(model, home, profile_name, profile, cfg.budget)
    return model


def make_embeddings(profile: ModelProfile, secrets: Secrets) -> Embeddings:
    env_name = key_env_for(profile)
    key = secrets.get(env_name) if env_name else None
    if profile.provider == "openai-compatible":
        # One retry and a short timeout: a down local server must not stall turns.
        return OpenAIEmbeddings(
            base_url=profile.base_url,
            api_key=key or "none",  # pyright: ignore[reportArgumentType] (langchain accepts a plain str key)
            model=profile.model,
            check_embedding_ctx_length=False,
            max_retries=1,
            timeout=30,
        )
    kwargs: dict[str, Any] = {}
    if key:
        kwargs["api_key"] = key
    if profile.base_url:
        kwargs["base_url"] = profile.base_url
    return init_embeddings(f"{profile.provider}:{profile.model}", **kwargs)


def model_id_for(profile: ModelProfile) -> str:
    return f"{profile.provider}:{profile.model}@{profile.base_url or ''}"


def search_setting(home: Path) -> tuple[Any, ...] | None:
    """What search uses now (profile and key), to tell whether an open session
    still fits; None when the config cannot be read. Never log or print it."""
    from fathom.core.config import load_config

    try:
        cfg = load_config(home)
    except Exception:  # noqa: BLE001 - a broken config is shown elsewhere
        return None
    name = cfg.search.embedding_profile
    profile = cfg.models.get(name) if name else None
    env = key_env_for(profile) if profile else None
    return (name, profile, Secrets(home).get(env) if env else None)


def embeddings_for(
    cfg: FathomConfig, secrets: Secrets
) -> tuple[Embeddings, str] | None:
    """The configured embeddings and their model id, or None when disabled."""
    name = cfg.search.embedding_profile
    if name is None:
        return None
    if EMBEDDINGS_OVERRIDE is not None:
        return EMBEDDINGS_OVERRIDE(name), f"override:{name}"
    from fathom.core import dummy

    if dummy.enabled():
        return dummy.DummyEmbeddings(), "dummy"
    if name not in cfg.models:
        raise KeyError(
            f"unknown model profile '{name}' (known: {', '.join(sorted(cfg.models))})"
        )
    profile = cfg.models[name]
    if profile.kind != "embedding":
        raise ValueError(
            f"model profile '{name}' has kind '{profile.kind}', not 'embedding'"
        )
    return make_embeddings(profile, secrets), model_id_for(profile)
