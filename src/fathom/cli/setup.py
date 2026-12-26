"""``fathom setup``: choose the model Fathom uses, one question at a time.

Asks where the model runs, its address and key, shows the models the server
offers and saves the choice (``fathom.core.model_setup``). No model is called.
``--search`` does the same for the embedding model search uses, which is a
choice of its own, and then offers to rebuild the search index with it.
Registered on the main app by ``fathom.cli.app`` (``register``).
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import typer
from rich.console import Console

from fathom.core import model_setup as ms
from fathom.core.config import fathom_home, load_config
from fathom.core.doctor import as_typed
from fathom.core.models import is_this_computer
from fathom.core.search.indexer import open_indexer
from fathom.core.secrets import Secrets
from fathom.core.settings import SettingsError, set_search_model
from fathom.core.vault import Vault

SHOWN = 20  # models listed by number; the rest by name


def _stdin_is_tty() -> bool:
    return sys.stdin.isatty()


def _say(text: str) -> None:
    Console().print(text, markup=False, highlight=False, soft_wrap=True)


def offer_setup(home: Path, ask: bool | None = None) -> None:
    """When the default model cannot answer yet, offer to set one up (or, when
    nobody is there to answer, say how)."""
    from fathom.core import dummy

    if dummy.enabled():
        return
    if ms.default_problem(load_config(home), Secrets(home)) != "missing":
        return
    if not (_stdin_is_tty() if ask is None else ask):
        _say(as_typed("Next, choose a model: fathom setup"))
        return
    _say("No model is set up yet.")
    if typer.confirm("Set one up now?", default=True):
        run_wizard(home)
    else:
        _say(as_typed("Later: fathom setup"))


OFF = "off"  # --search only: no embedding model


def _ask_choice(kind: ms.Kind = "chat") -> ms.Choice | None:
    """The choice; None for "words only", which only search offers."""
    choices = ms.choices_for(kind)
    _say(
        "\nWhere does your search (embedding) model run?"
        if kind == "embedding"
        else "\nWhere does your model run?"
    )
    for i, c in enumerate(choices, 1):
        _say(f"  {i}. {c.label}\n     {c.hint}")
    last = len(choices)
    if kind == "embedding":
        last += 1
        _say(f"  {last}. Nowhere\n     Search matches words only, not meaning.")
    while True:
        n = typer.prompt("Number", default="1").strip()
        if n.isdigit() and 1 <= int(n) <= last:
            return choices[int(n) - 1] if int(n) <= len(choices) else None
        _say(f"Answer a number from 1 to {last}.")


def _ask_url(c: ms.Choice) -> str:
    if not c.ask_url:
        return ""
    while True:
        url = typer.prompt(
            "Server address (it usually ends in /v1)", default=c.base_url or None
        )
        try:
            return ms.clean_url(url)
        except SettingsError as e:
            _say(f"  {e}")


def _ask_key(c: ms.Choice, stored: bool) -> str:
    if c.key == "none":
        return ""
    if c.key_url:
        _say(f"Get a key at {c.key_url}")
    empty = (
        "Enter keeps the one stored"
        if stored
        else "Enter if it needs none"
        if c.key == "optional"
        else "Enter to add it later"
    )
    return typer.prompt(
        f"API key (hidden; {empty})", default="", show_default=False, hide_input=True
    ).strip()


def _ask_model(c: ms.Choice, models: list[str]) -> str:
    shown = models[:SHOWN]
    for i, m in enumerate(shown, 1):
        _say(f"  {i}. {m}")
    if len(models) > SHOWN:
        _say(f"  … and {len(models) - SHOWN} more: type the name")
    label = "Model (number or name)" if models else f"Model name (such as {c.example})"
    while True:
        answer = typer.prompt(label).strip()
        if answer in models or not models:
            if answer:
                return answer
        elif answer.isdigit() and 1 <= int(answer) <= len(shown):
            return shown[int(answer) - 1]
        elif answer and typer.confirm(
            f"The server does not list {answer}. Use it anyway?", default=False
        ):
            return answer


def run_wizard(
    home: Path,
    *,
    server: str | None = None,
    url: str | None = None,
    model: str | None = None,
    name: str | None = None,
    check: bool = True,
    make_default: bool = True,
    kind: ms.Kind = "chat",
) -> None:
    search = kind == "embedding"
    if search and (name or not make_default):
        raise SettingsError("--search takes no --name or --no-default")
    if search and server == OFF:
        _search_off(home)
        return
    if not make_default and not name:
        raise SettingsError("--no-default needs --name: what to call the added model")
    c = ms.choice(server, kind) if server else None
    if c is not None and url and not c.ask_url:
        raise SettingsError(
            f"--server {c.id} takes no --url. For a server in front of it, use "
            "--server compatible, or base_url: in config.yaml"
        )
    if c is None and url:
        c = ms.choice("compatible", kind)
    c = c or _ask_choice(kind)
    if c is None:
        _search_off(home)
        return
    cfg = load_config(home)
    profile = name or (
        ms.search_profile_name(cfg) if search else cfg.orchestrator.model
    )
    while True:
        base = ms.clean_url(url) if url and c.ask_url else _ask_url(c)
        stored = ms.stored_key(home, profile, c.provider, base)
        key = _ask_key(c, bool(stored))
        models: list[str] = []
        if not check or (c.key == "needed" and not (key or stored)):
            break
        _say("Asking the server for its models (no tokens are spent)…")
        got = ms.list_models(c.provider, base, key or stored, kind=kind)
        _say(f"  {got.message}")
        models = got.models
        if got.ok or not typer.confirm("Try the address and key again?", default=True):
            break
        url = None  # ask for it this time
    chosen = model or _ask_model(c, models)
    saved = ms.save_model(
        home,
        provider=c.provider,
        base_url=base,
        api_key=key,
        model=chosen,
        name=profile,
        make_default=make_default,
        key_needed=c.key == "needed",
        kind=kind,
    )
    is_default = load_config(home).orchestrator.model == saved.name
    where = f" at {base}" if base else f" ({c.label})"
    what = f"the default model ({saved.name})" if is_default else saved.name
    if search:
        what = f"the search model ({saved.name})"
    _say(f"\nSaved: {what} is {chosen}{where}.")
    if saved.key_env and key:
        _say(f"The key is stored as {saved.key_env} in .env in your Fathom home.")
    elif saved.key_env and not saved.key_set:
        _say(as_typed(f"Its key is still to add: fathom secret set {saved.key_env}"))
    if saved.price_removed:
        _say("The old model's price was removed; set the new one in Settings → Usage.")
    if saved.removed:
        _say(f"Removed unused example models: {', '.join(saved.removed)}.")
    if search:
        _offer_index(home, ready=not saved.key_env or saved.key_set)
        return
    _say(as_typed("Search by meaning has a model of its own: fathom setup --search"))
    _say(as_typed("Next: fathom doctor --connect"))


def _search_off(home: Path) -> None:
    set_search_model(home, None)
    _say("Saved: search matches words only. The model's settings are kept.")


def _offer_index(home: Path, ready: bool) -> None:
    """Rebuild the search index with the model just chosen, if the owner
    agrees: every page goes through it, which takes time and may cost money."""
    cfg = load_config(home)
    profile = cfg.models[cfg.search.embedding_profile or ""]
    if not ready:
        _say(as_typed("Then build the search index: fathom reindex"))
        return
    host = urlsplit(profile.base_url or "").hostname or profile.provider
    _say(
        "The search index is built with this model from the text of your pages and "
        "the sources you added."
        + (
            ""
            if is_this_computer(profile.base_url)
            else f" That text is sent to {host}, which may charge for it."
        )
    )
    if not (_stdin_is_tty() and typer.confirm("Build it now?", default=True)):
        _say(
            as_typed(
                "Fathom builds it at your next message, or now with: fathom reindex"
            )
        )
        return
    _say("Building the search index…")
    indexer = open_indexer(cfg, Vault(cfg.vault), Secrets(home))
    try:
        report = indexer.sync()
    finally:
        indexer.close()
    if report.error:
        _say(f"  {report.error}")
        _say(
            as_typed(
                "Until this works, search matches words only. Try: fathom doctor --connect"
            )
        )
        return
    _say(f"  Done: {report.files_indexed} files indexed. Search works by meaning.")


def register(app: typer.Typer, clean_errors: Callable[..., Any]) -> None:
    @app.command("setup")
    @clean_errors
    def setup_cmd(
        server: str | None = typer.Option(
            None,
            "--server",
            help=f"Where the model runs: {', '.join(c.id for c in ms.CHOICES)}.",
        ),
        url: str | None = typer.Option(
            None, "--url", help="The server's address, such as https://host/v1."
        ),
        model: str | None = typer.Option(None, "--model", help="The model's name."),
        name: str | None = typer.Option(
            None,
            "--name",
            help="Save as this model profile (default: the default model's).",
        ),
        default: bool = typer.Option(
            True,
            "--default/--no-default",
            help="Make it the default model, or only add it (with --name).",
        ),
        check: bool = typer.Option(
            True, "--check/--no-check", help="Ask the server for its models."
        ),
        search: bool = typer.Option(
            False,
            "--search",
            help="Set up the search (embedding) model instead; the chat model stays "
            f"as it is. --server: {', '.join(c.id for c in ms.SEARCH_CHOICES)}, {OFF}.",
        ),
    ) -> None:
        """Set up the model Fathom uses: any OpenAI-compatible server,
        Anthropic, OpenAI or a local one. Asks for what you do not give; the
        key is always asked for, never an option (it would stay in your
        shell's history)."""
        run_wizard(
            fathom_home(),
            server=server,
            url=url,
            model=model,
            name=name,
            check=check,
            make_default=default,
            kind="embedding" if search else "chat",
        )
