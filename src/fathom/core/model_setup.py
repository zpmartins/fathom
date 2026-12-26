"""Setting up a model: the choices, the check and the save behind
``fathom setup`` and Settings → Keys & models → **Set up a model**; and, on its
own, the search (embedding) model: ``fathom setup --search`` and **Set up the
search model**.

Fathom talks to any OpenAI-compatible server (a company gateway, a hosted
service, a model on this computer) with an address, a key and a model name;
Anthropic and OpenAI need only the key and the model name. Nothing here runs a
model: the check asks the server for its list of models (``GET /models``),
which spends no tokens.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

from fathom.core.config import FathomConfig, ModelProfile, load_config
from fathom.core.models import DEFAULT_KEY_ENV, is_local, key_env_for, model_problem
from fathom.core.secrets import Secrets, set_secret
from fathom.core.settings import (
    _LOCK,
    SettingsError,
    _atomic_write,
    model_uses,
    remove_model_profile,
    save_model_profile,
    set_default_model,
    set_price,
    set_search_model,
)

TIMEOUT_S = 15.0
COMPATIBLE = "openai-compatible"
Kind = Literal["chat", "embedding"]


@dataclass(frozen=True)
class Choice:
    """One answer to "where does your model run?"."""

    id: str
    label: str
    hint: str
    provider: str
    base_url: str = ""  # filled in for the owner, who can change it
    ask_url: bool = True
    key: Literal["needed", "optional", "none"] = "needed"
    key_url: str = ""  # where a key is made
    example: str = ""  # what a model name looks like there

    def as_json(self) -> dict[str, Any]:
        return asdict(self)


CHOICES: tuple[Choice, ...] = (
    Choice(
        "compatible",
        "Any OpenAI-compatible server",
        "A company gateway, Azure OpenAI, LiteLLM, vLLM or a hosted service: "
        "you need its address, a key and a model name.",
        COMPATIBLE,
        key="optional",
        example="my-model",
    ),
    Choice(
        "ollama",
        "Ollama, on this computer",
        "No key, and nothing leaves the computer. Start it and pull a model first.",
        COMPATIBLE,
        base_url="http://localhost:11434/v1",
        key="none",
        example="qwen3:32b",
    ),
    Choice(
        "lmstudio",
        "LM Studio, on this computer",
        "No key, and nothing leaves the computer. Start its local server first.",
        COMPATIBLE,
        base_url="http://localhost:1234/v1",
        key="none",
        example="qwen3-32b",
    ),
    Choice(
        "openai",
        "OpenAI",
        "An API key from the OpenAI platform.",
        "openai",
        ask_url=False,
        key_url="https://platform.openai.com/api-keys",
        example="gpt-5",
    ),
    Choice(
        "anthropic",
        "Anthropic (Claude)",
        "An API key from the Claude Console; a Claude subscription is not one.",
        "anthropic",
        ask_url=False,
        key_url="https://platform.claude.com/settings/keys",
        example="claude-sonnet-5-6",
    ),
    Choice(
        "openrouter",
        "OpenRouter",
        "One key for models of many providers.",
        COMPATIBLE,
        base_url="https://openrouter.ai/api/v1",
        key_url="https://openrouter.ai/keys",
        example="provider/model",
    ),
)

# Where an embedding model can run. Anthropic has none.
SEARCH_CHOICES: tuple[Choice, ...] = (
    Choice(
        "ollama",
        "Ollama, on this computer",
        "No key, and your pages stay on the computer. Pull an embedding model first.",
        COMPATIBLE,
        base_url="http://localhost:11434/v1",
        key="none",
        example="nomic-embed-text",
    ),
    Choice(
        "lmstudio",
        "LM Studio, on this computer",
        "No key, and your pages stay on the computer. Load an embedding model first.",
        COMPATIBLE,
        base_url="http://localhost:1234/v1",
        key="none",
        example="text-embedding-nomic-embed-text-v1.5",
    ),
    Choice(
        "compatible",
        "Any OpenAI-compatible server",
        "Another computer, a company gateway or a hosted service: you need its "
        "address, maybe a key, and a model name.",
        COMPATIBLE,
        key="optional",
        example="my-embedding-model",
    ),
    Choice(
        "openai",
        "OpenAI",
        "An API key from the OpenAI platform.",
        "openai",
        ask_url=False,
        key_url="https://platform.openai.com/api-keys",
        example="text-embedding-3-small",
    ),
)


def choices_for(kind: Kind) -> tuple[Choice, ...]:
    return SEARCH_CHOICES if kind == "embedding" else CHOICES


def choice(choice_id: str, kind: Kind = "chat") -> Choice:
    choices = choices_for(kind)
    for c in choices:
        if c.id == choice_id:
            return c
    raise SettingsError(
        f"no choice {choice_id!r} (choices: {', '.join(c.id for c in choices)})"
    )


def clean_url(url: str | None) -> str:
    """The server's address as the client needs it: no trailing slash, and not
    the full address of a call (``…/chat/completions``)."""
    url = (url or "").strip().rstrip("/")
    for tail in ("/chat/completions", "/completions", "/embeddings", "/models"):
        if url.endswith(tail):
            url = url[: -len(tail)].rstrip("/")
            break
    if not url:
        raise SettingsError(
            "give the server's address, e.g. https://llm.example.com/v1"
        )
    bad = SettingsError("the address starts with http:// or https://")
    if not url.startswith(("http://", "https://")) or any(c.isspace() for c in url):
        raise bad
    try:
        parts = urlsplit(url)
        host, _ = parts.hostname, parts.port  # a bad port raises here
    except ValueError:
        raise bad from None
    if not host:
        raise bad
    if parts.username is not None or parts.password is not None:
        raise SettingsError("leave the user name and password out of the address")
    if parts.query or parts.fragment:
        raise SettingsError("leave everything from ? or # on out of the address")
    return url


# -- is a model set up? -----------------------------------------------------------

# Homes made before `fathom setup` started with these profiles. While their key
# is not set nobody chose them, so they count as "no model yet".
_SHIPPED = {
    "main": ModelProfile(
        provider="anthropic",
        model="claude-sonnet-5-5",
        api_key_env="ANTHROPIC_API_KEY",
    ),
    "fast": ModelProfile(
        provider="anthropic",
        model="claude-haiku-5-5",
        api_key_env="ANTHROPIC_API_KEY",
    ),
    "local": ModelProfile(
        provider=COMPATIBLE,
        base_url="http://localhost:11434/v1",
        model="qwen3:32b",
        api_key_env="OLLAMA_KEY",
    ),
}

_SHIPPED_EMBEDDING = ModelProfile(
    provider=COMPATIBLE,
    base_url="http://localhost:11434/v1",
    model="nomic-embed-text",
    kind="embedding",
)


def never_chosen(name: str, profile: ModelProfile | None, secrets: Secrets) -> bool:
    """Is this an example an older Fathom shipped that cannot work, as its key
    was never set? (The Ollama example works without one.)"""
    return (
        profile is not None
        and _untouched_example(name, profile, secrets)
        and not is_local(profile.base_url)
    )


def _untouched_example(
    name: str, profile: ModelProfile | None, secrets: Secrets
) -> bool:
    if profile is None or profile != _SHIPPED.get(name):
        return False
    env = key_env_for(profile)
    return bool(env) and not secrets.is_set(env)


def default_problem(cfg: FathomConfig, secrets: Secrets) -> str | None:
    """``"missing"``, ``"key"`` or None for the default model (``model_problem``)."""
    name = cfg.orchestrator.model
    profile = cfg.models.get(name)
    if never_chosen(name, profile, secrets):
        return "missing"
    return model_problem(profile, secrets)


# -- the check: what models does this server have? ----------------------------------


@dataclass
class Listing:
    ok: bool
    message: str
    models: list[str] = field(default_factory=list)
    # the ones named like embedding models, when those are asked for
    suggested: list[str] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        return asdict(self)


_API = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
}


def stored_key(home: Path, name: str, provider: str, base_url: str) -> str | None:
    """The key already stored for this very server (``_stored_env``)."""
    secrets = Secrets(home)
    env = _stored_env(load_config(home), secrets, name, provider, base_url)
    return secrets.get(env) if env else None


def _stored_env(
    cfg: FathomConfig, secrets: Secrets, name: str, provider: str, base_url: str
) -> str | None:
    """The name of the key to use when none is typed: the one profile ``name``
    has, the provider's usual one, or that of another profile of the same
    server. A stored key is never sent to a newly typed address, nor a key
    that another server's profile reads to this one."""
    old = cfg.models.get(name)
    env = key_env_for(old) if old is not None else None
    if env and _same_server(old, provider, base_url):
        return env
    taken = _read_elsewhere(cfg, provider, base_url)
    usual = DEFAULT_KEY_ENV.get(provider)
    if usual and usual not in taken and secrets.is_set(usual):
        return usual
    for n, p in cfg.models.items():
        env = key_env_for(p)
        if n == name or not env or not _same_server(p, provider, base_url):
            continue
        if env not in taken and secrets.is_set(env):
            return env
    return None


def _same_server(old: ModelProfile | None, provider: str, base_url: str) -> bool:
    return (
        old is not None
        and old.provider == provider
        and (old.base_url or "").rstrip("/") == base_url
    )


def _read_elsewhere(
    cfg: FathomConfig, provider: str, base_url: str, skip: str | None = None
) -> set[str]:
    """The key names that profiles of other servers read (``skip`` aside)."""
    return {
        env
        for n, p in cfg.models.items()
        if n != skip
        and not _same_server(p, provider, base_url)
        and (env := key_env_for(p))
    }


_EMBEDDING_RE = re.compile(r"embed|(^|[/_-])(bge|gte|e5|minilm)([_-]|$)", re.IGNORECASE)


def list_models(
    provider: str,
    base_url: str,
    key: str | None,
    client: httpx.Client | None = None,
    kind: Kind = "chat",
) -> Listing:
    """Ask the server for its models (no tokens). Never raises for a server or
    key that does not work; the message says what to look at, never the key."""
    base = _API.get(provider) or clean_url(base_url)
    headers = {}
    if provider == "anthropic":
        headers = {"x-api-key": key or "", "anthropic-version": "2023-06-01"}
    elif key:
        headers = {"Authorization": f"Bearer {key}"}
    params = {"limit": "1000"} if provider == "anthropic" else None
    own = client is None
    client = client or httpx.Client(timeout=TIMEOUT_S)
    host = urlsplit(base).netloc
    try:
        r = client.get(f"{base}/models", headers=headers, params=params)
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        if isinstance(exc, (ValueError, httpx.LocalProtocolError)):
            return Listing(
                False, "The key has characters a key cannot have; paste it again."
            )
        return Listing(
            False,
            f"Cannot reach {host} ({type(exc).__name__}). Is the address right and "
            "the server running?",
        )
    finally:
        if own:
            client.close()
    if r.status_code in (401, 403):
        return Listing(
            False,
            f"{host} refused the key ({r.status_code})."
            if key
            else f"{host} needs a key ({r.status_code}).",
        )
    if r.status_code == 404:
        hint = "" if base.endswith("/v1") else " Most addresses end in /v1."
        return Listing(
            False, f"{host} answered, but has no list of models at {base}/models.{hint}"
        )
    try:
        data = r.json().get("data") if r.is_success else None
        ids = sorted({str(m["id"]) for m in data or [] if m.get("id")})
    except (ValueError, AttributeError, TypeError, KeyError):
        ids = []
    if not ids:
        return Listing(
            False,
            f"{host} answered {r.status_code} without a list of models. You can "
            "still type the model's name.",
        )
    n = len(ids)
    message = f"{host} answered: {n} model{'' if n == 1 else 's'}."
    if kind == "chat":
        return Listing(True, message, ids)
    # Lists do not say what a model does; names of embedding models mostly do.
    found = [m for m in ids if _EMBEDDING_RE.search(m)]
    message += (
        f" {len(found)} named like an embedding model."
        if found
        else " None is named like an embedding model; a chat model cannot do this."
    )
    rest = [m for m in ids if m not in found]
    return Listing(True, message, found + rest, found)


# -- the save -------------------------------------------------------------------------


@dataclass
class Saved:
    name: str
    key_env: str | None
    key_set: bool
    removed: list[str]  # example profiles of older versions, never used
    price_removed: bool  # the old model's price does not fit the new one

    def as_json(self) -> dict[str, Any]:
        return asdict(self)


def _key_name(
    cfg: FathomConfig,
    secrets: Secrets,
    name: str,
    provider: str,
    base_url: str,
    typed: str,
    kind: Kind,
) -> str:
    """The secret this profile's key goes under: never one another server's
    profile reads, so setting up one model cannot break another. With no key
    ``typed``, never a name that already holds some other server's key either.
    A key typed for the search model never replaces a key something else may use."""
    word = name.upper().replace("-", "_")
    usual = DEFAULT_KEY_ENV.get(provider)
    names = [usual] if usual else []
    if kind == "chat" and name == cfg.orchestrator.model:
        names.append("MODEL_API_KEY")
    names.append(f"{word}_MODEL_API_KEY")
    names += [f"{word}_MODEL_API_KEY_{i}" for i in range(2, 100)]
    taken = _read_elsewhere(cfg, provider, base_url, skip=name if typed else None)
    if typed and kind == "embedding":
        taken |= _others_keys(cfg, secrets, name, typed)
        if usual and secrets.get(usual) not in (None, typed):
            taken.add(usual)
    elif typed:
        taken |= _others_keys(cfg, secrets, name, typed, kind="embedding")
    for env in names:
        if env in taken:
            continue
        if not typed and env != usual and secrets.is_set(env):
            continue
        return env
    raise SettingsError("no free name for the key; pass a new profile name")


def _others_keys(
    cfg: FathomConfig,
    secrets: Secrets,
    name: str,
    key: str,
    kind: Kind | None = None,
) -> set[str]:
    """The key names other profiles (of ``kind``) read that hold something else than ``key``."""
    return {
        env
        for n, p in cfg.models.items()
        if n != name
        and kind in (None, p.kind)
        and (env := key_env_for(p))
        and secrets.get(env) != key
    }


def search_profile_name(cfg: FathomConfig) -> str:
    """The profile the search wizard writes: the one search uses, or, when
    search uses none, the first free name (the shipped example counts as free)."""
    current = cfg.search.embedding_profile
    if current in cfg.models and cfg.models[current].kind == "embedding":
        return current
    for name in (current, "embedding", "search"):
        if name and cfg.models.get(name) in (None, _SHIPPED_EMBEDDING):
            return name
    return next(n for i in range(2, 1000) if (n := f"embedding-{i}") not in cfg.models)


def save_model(
    home: Path,
    *,
    provider: str,
    model: str,
    base_url: str | None = None,
    api_key: str | None = None,
    name: str | None = None,
    make_default: bool = True,
    key_needed: bool = False,
    kind: Kind = "chat",
) -> Saved:
    """Write the profile (``name``; by default the one the default model
    uses), store its key in ``.env`` and make it the default model. With
    ``key_needed`` and no key yet, the profile names the secret still to add.

    With ``kind="embedding"`` the same for the model search uses, which the
    chat models never share a profile with: neither changes the other."""
    home = Path(home)
    if not make_default and not (name or "").strip():
        raise SettingsError("give the new model a name, or it replaces the default one")
    if provider not in (COMPATIBLE, *DEFAULT_KEY_ENV):
        raise SettingsError(f"unknown provider {provider!r}")
    if kind == "embedding" and provider == "anthropic":
        raise SettingsError("Anthropic has no embedding models; choose another server")
    cfg = load_config(home)
    secrets = Secrets(home)
    name = (name or "").strip() or (
        search_profile_name(cfg) if kind == "embedding" else cfg.orchestrator.model
    )
    url = clean_url(base_url) if provider == COMPATIBLE else ""
    key = (api_key or "").strip()
    model = model.strip()
    old = cfg.models.get(name)
    same = _same_server(old, provider, url)
    if key:
        env = key_env_for(old) if old and same else None
        taken = _read_elsewhere(cfg, provider, url)
        if kind == "embedding":
            taken |= _others_keys(cfg, secrets, name, key)
        if env in taken:
            env = None
    else:
        env = _stored_env(cfg, secrets, name, provider, url)
    if env is None and (key or key_needed or provider in DEFAULT_KEY_ENV):
        env = _key_name(cfg, secrets, name, provider, url, key, kind)
    config = home / "config.yaml"
    with _LOCK:
        before = config.read_text(encoding="utf-8")
        _write_profile(home, name, provider, model, url, env, kind, create=old is None)
        if key and env:
            try:
                set_secret(home, env, key)
            except (OSError, ValueError) as exc:
                # else the new server would be sent the old server's key
                _atomic_write(config, before)
                raise SettingsError(
                    f"the key could not be stored in .env ({type(exc).__name__}); "
                    "nothing was changed"
                ) from None
    price_removed = bool(old and old.price and (not same or old.model != model))
    if price_removed:
        set_price(home, name, None)
    if kind == "embedding":
        if make_default and name != cfg.search.embedding_profile:
            set_search_model(home, name)
    elif make_default and name != cfg.orchestrator.model:
        set_default_model(home, name)
    return Saved(
        name=name,
        key_env=env,
        key_set=bool(env) and Secrets(home).is_set(env or ""),
        removed=_remove_examples(home) if kind == "chat" else [],
        price_removed=price_removed,
    )


def _write_profile(
    home: Path,
    name: str,
    provider: str,
    model: str,
    url: str,
    env: str | None,
    kind: Kind,
    create: bool,
) -> None:
    fields = {
        "provider": provider,
        "model": model,
        "base_url": url or None,
        "api_key_env": env,
        "kind": kind,
    }
    save_model_profile(home, name, fields, create=create)


def _remove_examples(home: Path) -> list[str]:
    """Drop the example profiles an older version shipped when nothing uses
    them and their key was never set: they only ask for keys nobody needs."""
    cfg = load_config(home)
    secrets = Secrets(home)
    uses = model_uses(home)
    out = []
    for name in ("fast", "local"):
        profile = cfg.models.get(name)
        if not uses.get(name) and _untouched_example(name, profile, secrets):
            remove_model_profile(home, name)
            out.append(name)
    return out
