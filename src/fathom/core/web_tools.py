"""Web systems through the Chrome DevTools MCP server (``chrome-devtools``).

``wrap_web_tools`` wraps the server's tools for one agent. The wrappers keep
the browser's state as the agent drives it, and the ``context_of`` they return
tells the approval middleware where each call goes:

- the current URL, set from a navigation's ``url`` after the call succeeds;
- the uid → label map of the last ``take_snapshot``, so a ``click`` carries
  ``target = <label>`` for the policy and the audit (never for the tool);
- the system whose ``hosts`` and ``paths`` hold the URL (the target URL for a
  navigation, else the current URL): ``source = system:<name>`` with its
  limits; no system means ``mcp:chrome-devtools`` with an ``ask`` floor, and
  a registered web system this agent does not bind is denied (as
  ``http_request`` to an unbound system is);
- the system's ``explore_mode`` and ``max_pages`` as floors.

The agent never types credentials: the owner logs in to web systems in the
Chrome profile the server attaches to.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.tools import BaseTool, StructuredTool

from fathom.core.approval_middleware import CallContext, current_call
from fathom.core.policy import decision_rank
from fathom.core.systems import SystemGate, SystemSpec, url_in_system

# chrome-devtools-mcp tool names (from its README); the only place they live.
# Tools of the server not listed here are treated as actions.
WEB_NAV_TOOLS = frozenset(
    {"navigate_page", "new_page", "select_page", "navigate_page_history"}
)
WEB_READ_TOOLS = frozenset(
    {
        "list_pages",
        "take_snapshot",
        "take_screenshot",
        "wait_for",
        "list_console_messages",
        "list_network_requests",
    }
)
WEB_ACTION_TOOLS = frozenset(
    {
        "click",
        "fill",
        "fill_form",
        "hover",
        "drag",
        "press_key",
        "upload_file",
        "evaluate_script",
        "handle_dialog",
    }
)

CHROME_SERVER = "chrome-devtools"
CHROME_SOURCE = f"mcp:{CHROME_SERVER}"
CHROME_MISSING = "web systems need the chrome-devtools MCP server in mcp.json"
OUTSIDE = "outside registered systems"

# Navigations whose ``url`` argument is where they go (``navigate_page`` with a
# ``type`` other than ``url`` goes back, forward or reloads instead).
_URL_NAV_TOOLS = frozenset({"navigate_page", "new_page"})
# A snapshot line: ``uid=<id> <role> "<name>"``. Greedy up to the line's last
# quote, so a name holding a quote never yields a shorter (safe-looking) label.
_UID_LINE = re.compile(r"\s*uid=(\S+)")
_SNAPSHOT_LINE = re.compile(r'\s*uid=(\S+)\s+\S+\s+"(.*)"')
# A ``list_pages`` line: ``<index>: <url>`` and `` [selected]`` on the page the
# tools act on.
_PAGE_LINE = re.compile(r"\s*\d+: (\S+)( \[selected\])?\s*")

Floor = tuple[Literal["ask", "deny"], str]


@dataclass
class _Browser:
    url: str | None = None
    labels: dict[str, str] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)


def _target_url(name: str, args: dict) -> tuple[bool, Any]:
    """``(True, url)`` when the navigation goes to its ``url`` argument."""
    if name not in _URL_NAV_TOOLS or args.get("type") not in (None, "url"):
        return False, None
    return True, args.get("url")


def parse_labels(snapshot: str) -> dict[str, str]:
    """uid → name from a snapshot's ``uid=<id> <role> "<name>"`` lines.

    Every line starting with ``uid=`` counts, matched or not: a uid seen on two
    lines or on a malformed line is dropped (unknown, not guessed), so a name
    holding a newline cannot forge a line for its own uid or another's."""
    labels: dict[str, str] = {}
    dropped: set[str] = set()
    for line in snapshot.splitlines():
        head = _UID_LINE.match(line)
        if head is None:
            continue
        uid = head.group(1)
        full = _SNAPSHOT_LINE.fullmatch(line)
        if uid in labels or uid in dropped or full is None or full.group(1) != uid:
            dropped.add(uid)
            continue
        labels[uid] = full.group(2)
    return {k: v for k, v in labels.items() if k not in dropped}


def parse_selected_url(pages: str) -> str | None:
    """The URL of the one ``[selected]`` page in a ``list_pages`` result; None
    when there is none, more than one, or the text has no page lines."""
    selected = []
    for line in pages.splitlines():
        m = _PAGE_LINE.fullmatch(line)
        if m is not None and m.group(2):
            selected.append(m.group(1))
    return selected[0] if len(selected) == 1 else None


def _failed(result: Any) -> bool:
    """A tool result that reports an error (the hub returns ``Error: ...``)."""
    text = getattr(result, "content", result)
    return isinstance(text, str) and text.startswith("Error:")


def _navs_before(messages: tuple, call_id: str, spec: SystemSpec) -> int:
    """Navigations to ``spec`` in the agent's messages up to and including
    ``call_id`` (0 when it is not found). One with no URL counts too: counting
    more can only tighten the page limit."""
    n = 0
    for msg in messages:
        for tc in getattr(msg, "tool_calls", None) or []:
            args = tc.get("args") if isinstance(tc, dict) else None
            if tc.get("name") in WEB_NAV_TOOLS and isinstance(args, dict):
                has_url, url = _target_url(tc["name"], args)
                if not has_url or url_in_system(spec, url):
                    n += 1
            if tc.get("id") == call_id:
                return n
    return 0


def wrap_web_tools(
    tools: list[BaseTool], systems: dict[str, SystemSpec], gate: SystemGate
) -> tuple[list[BaseTool], Callable[[str, dict], CallContext]]:
    """The chrome-devtools ``tools`` wrapped for the ``web`` systems in
    ``systems``, and the ``context_of`` the approval middleware uses for them.
    A page of a web system in ``gate.systems`` but not in ``systems`` (one
    this agent does not bind) is denied."""
    web = [s for s in systems.values() if s.kind == "web"]
    unbound = [
        s for s in gate.systems.values() if s.kind == "web" and s.name not in systems
    ]
    browser = _Browser()
    lister = next((t for t in tools if t.name == "list_pages"), None)
    refreshed_for: list[str] = []  # the call id the URL was last read for

    def system_for(url: Any) -> SystemSpec | None:
        return next((s for s in web if url_in_system(s, url)), None)

    def refresh() -> str | None:
        """Read the selected page's URL from ``list_pages`` (the page may have
        moved on its own: a redirect, a link, the owner). Unknown (None) when
        the call fails or its answer is ambiguous. A new URL drops the labels."""
        url: str | None = None
        if lister is not None:
            try:
                result = lister.invoke({})
            except Exception:  # noqa: BLE001 - unknown is the safe answer
                result = None
            text = getattr(result, "content", result)
            if isinstance(text, str) and not _failed(text):
                url = parse_selected_url(text)
        with browser.lock:
            if url != browser.url or url is None:
                browser.labels = {}
            browser.url = url
        return url

    def context_of(name: str, args: dict) -> CallContext:
        args = args if isinstance(args, dict) else {}
        own = {k: v for k, v in args.items() if k != "target"}
        is_nav = name in WEB_NAV_TOOLS
        has_url, target_url = _target_url(name, args) if is_nav else (False, None)
        if not has_url:  # decided on the current page: read it afresh, once per call
            call = current_call()
            if call is None or not refreshed_for or refreshed_for[0] != call.id:
                refresh()
                refreshed_for[:] = [call.id] if call is not None else []
        with browser.lock:
            current, labels = browser.url, dict(browser.labels)
        spec = system_for(target_url if has_url else current)

        # The policy sees the call's own args; a click adds its label.
        policy_args: dict | None = own if "target" in args else None
        if name == "click":
            policy_args = dict(own)
            uid = own.get("uid")
            if isinstance(uid, str) and uid in labels:
                policy_args["target"] = labels[uid]

        if spec is None:
            other = next(
                (
                    s
                    for s in unbound
                    if url_in_system(s, target_url if has_url else current)
                ),
                None,
            )
            if other is not None:
                return CallContext(
                    source=f"system:{other.name}",
                    system=other.model_dump(mode="json"),
                    mcp_server=CHROME_SERVER,
                    floor="deny",
                    floor_reason=f"system {other.name} is not bound to this agent",
                    args=policy_args,
                )
            return CallContext(
                source=CHROME_SOURCE,
                floor="ask",
                floor_reason=OUTSIDE,
                args=policy_args,
            )
        floor: Floor | None = None

        def tighten(new: Floor | None) -> None:
            nonlocal floor
            if new is not None and (
                floor is None or decision_rank(new[0]) > decision_rank(floor[0])
            ):
                floor = new

        if is_nav:
            call = current_call()
            tighten(
                gate.check_pages(
                    spec,
                    call_id=call.id if call else None,
                    before=_navs_before(call.messages, call.id, spec) if call else 0,
                )
            )
            if spec.explore_mode == "step":
                tighten(("ask", "step mode: every navigation asks"))
        elif name not in WEB_READ_TOOLS and spec.explore_mode == "read-only":
            target = (policy_args or {}).get("target")
            if not (name == "click" and target in spec.safe_actions):
                tighten(("ask", "read-only mode: actions ask"))
        return CallContext(
            source=f"system:{spec.name}",
            system=spec.model_dump(mode="json"),
            mcp_server=CHROME_SERVER,
            floor=floor[0] if floor else None,
            floor_reason=floor[1] if floor else None,
            args=policy_args,
        )

    def wrap(tool: BaseTool) -> BaseTool:
        name = tool.name

        def run(**kwargs: Any) -> Any:
            kwargs.pop("target", None)  # the policy's, never the tool's
            with browser.lock:
                before = browser.url
            result = tool.invoke(kwargs)
            if name in WEB_READ_TOOLS:
                if name == "take_snapshot" and not _failed(result):
                    text = getattr(result, "content", result)
                    with browser.lock:
                        browser.labels = parse_labels(
                            text if isinstance(text, str) else ""
                        )
                return result
            # Navigations and actions may move the page (redirects, links,
            # submits): read where it is now, whatever the call returned.
            with browser.lock:
                browser.labels = {}
            after = refresh()
            if name not in WEB_NAV_TOOLS and after is not None and after != before:
                moved_to = system_for(after)
                if moved_to is not None:  # an action that opened a page
                    gate.count(moved_to.name, "pages")
            return result

        return StructuredTool(
            name=name,
            description=tool.description,
            args_schema=tool.args_schema,  # pyright: ignore[reportArgumentType] (MCP tools always carry a schema)
            func=run,
            metadata=tool.metadata,
        )

    return [wrap(t) for t in tools], context_of
