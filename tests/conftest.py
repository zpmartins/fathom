"""Shared fixtures: no test ever touches an embedding endpoint."""

from __future__ import annotations

from datetime import date

import pytest
from fakes import KeywordEmbeddings

from fathom.core import models


@pytest.fixture(autouse=True)
def _offline_embeddings(monkeypatch):
    monkeypatch.setattr(models, "EMBEDDINGS_OVERRIDE", lambda name: KeywordEmbeddings())


@pytest.fixture(autouse=True)
def _local_test_client(monkeypatch):
    """Fathom answers only the computer it runs on (ADR-0017): the test
    client calls it as a local browser would (127.0.0.1, Host 127.0.0.1)
    unless a test says otherwise."""
    from starlette import testclient

    init = testclient.TestClient.__init__

    def local_init(self, app, base_url="http://127.0.0.1", *args, **kwargs):
        kwargs.setdefault("client", ("127.0.0.1", 50000))
        init(self, app, base_url, *args, **kwargs)

    monkeypatch.setattr(testclient.TestClient, "__init__", local_init)



# The day the run started (conftest is imported before the test modules).
RUN_DAY = date.today()


def refreshed_today(old: object, run_day: date, today: date) -> object:
    """A module's ``TODAY`` taken again: only one that was ``date.today()``
    when the module was imported (the run's first day); a fixed date stays."""
    if isinstance(old, date) and old == run_day:
        return today
    if isinstance(old, str) and old == run_day.isoformat():
        return today.isoformat()
    return old


@pytest.fixture(autouse=True, scope="module")
def _today_when_the_module_runs(request):
    """A module's ``TODAY`` is taken when the module is imported (at
    collection), and the code under test reads the date when it runs: a run
    that crosses midnight would compare yesterday with today. Take it again
    as the module starts, before its own fixtures build data from it."""
    module = request.module
    if hasattr(module, "TODAY"):
        module.TODAY = refreshed_today(module.TODAY, RUN_DAY, date.today())
