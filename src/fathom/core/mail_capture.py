"""Capture from email (F-037): mail yourself a to-do, note or idea.

A mail **from one of your safe senders** (``mail_capture.safe_senders``,
the addresses you choose; with none, nothing is captured) whose subject carries the tag
(``[fathom]`` by default, anywhere in the subject, any case) becomes a quick
capture, exactly as if it had been typed in the Capture box:

- ``[fathom] Ask Ana about the budget @Ana by friday``: a to-do (the default);
- ``[fathom] note: Ravi prefers invoices before the 5th``: a note; the mail's
  body, if any, is added after the subject;
- ``[fathom] idea: a guild for the data people``: a note that starts "Idea:";
- ``[fathom] log: Reviewed the rollout for 45m``: a worklog line.

A **typed tag** names the kind outright (F-040), so the text needs no prefix:
``[fathom task]``, ``[fathom idea]``, ``[fathom note]`` and ``[fathom log]``
(also ``todo``, ``to-do`` and ``worklog``): the kind's word goes just before
the tag's closing bracket. The typed tag wins over a prefix in the text. A
tag with no closing bracket (``#fathom``) has no typed forms. A bracketed tag
with any other word (``[fathom urgent]``) is skipped and says why.

A subject that is only the tag takes its text from the body. ``RE:``,
``FW:`` and ``Fwd:`` in front are dropped. Dates such as "tomorrow" count
from when the mail arrived.

No model reads the mail, so nothing in it can steer an agent. Fathom's own
code calls one read tool of a mail MCP server: any server in ``mcp.json``,
named under ``mail_capture.source`` with the tool to call, its arguments, and
where each field is in the reply. Fathom knows no mail service by name
(ADR-0018). In dummy mode it reads the dummy mailbox, ``dummy-mailbox.json``
in the Fathom home.

The mail itself stays where it is: nothing is moved, flagged or deleted.
``<home>/mail-capture.json`` (0600) remembers the mails already seen (as
hashes of their ids, newest ``STATE_LIMIT``), when the last check ran, and
its latest results for the Settings screen. A tagged mail from anyone else
is skipped and remembered too, so it is never looked at again.

With ``mail_capture.review: true`` (F-039) a capture is not filed at once:
it waits in Waiting for you (``core/capture_review.py``) to be accepted,
edited or rejected. Off by default.
"""

from __future__ import annotations

import base64
import contextlib
import fcntl
import hashlib
import json
import logging
import os
import re
import secrets
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fathom.core.config import FathomConfig, load_config
from fathom.core.connections import blocked
from fathom.core.mail_files import Kept, MailFile, files_note, from_item
from fathom.core.quick_capture import MAX_TEXT, add_capture
from fathom.core.vault import Vault

JOB_ID = "fathom:mail-capture"
# Dummy mode (F-034): a pretend mailbox in the Fathom home, filled by `fathom capture-mail send` or Settings.
DUMMY_FILE = "dummy-mailbox.json"
DUMMY_SERVER = "dummy mailbox"
DUMMY_KEEP = 200
# Dummy mode trusts this sender too (only the dummy mailbox is read then), so
# a test mail works before any safe sender is set.
DUMMY_SENDER = "you@dummy.example"
DUMMY_SPEC: dict[str, Any] = {
    "server": DUMMY_SERVER,
    "tool": DUMMY_FILE,
    "args": {},
    "items": "mails",
    "id": "id",
    "subject": "subject",
    "from": "from",
    "received": "received",
    "body": "body",
    # F-041: a dummy mail carries its files, bytes and all
    "attachments": {
        "from_item": "attachments",
        "id": "id",
        "name": "name",
        "size": "size",
        "inline": "inline",
        "bytes": "bytes",
    },
}
DUMMY_FILE_LIMIT = 2 * 1024 * 1024  # one file in the dummy mailbox
NO_SOURCE = (
    "no mail source: pick an MCP server that reads mail under Settings → "
    "Integrations → Capture from email (mail_capture.source in config.yaml). "
    "To try it with no mail server, "
    "use dummy mode: fathom --dummy capture-mail send ..."
)
STATE_FILE = "mail-capture.json"
STATE_LIMIT = 5000
RESULTS_KEPT = 20
CHECK_FAILED = "(the check could not run)"
MAX_BODY = 1500
MAX_MESSAGES = 50  # per check; the rest waits for the next one
MAX_REPLY_CHARS = 2_000_000
_REPLY_PREFIX_RE = re.compile(r"^\s*(?:(?:re|fw|fwd|aw|wg|tr)\s*:\s*)+", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]*>")
_ADDRESS_RE = re.compile(r"[^@\s<>\"',;:()]+@[^@\s<>\"',;:()]+\.[A-Za-z]{2,}")
_DROP_RE = re.compile(r"<(script|style|head)\b.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_BREAK_RE = re.compile(r"<(?:br|/p|/div|/li|/tr|/h[1-6])\b[^>]*>", re.IGNORECASE)
log = logging.getLogger("fathom.mail_capture")


class MailCaptureError(Exception):
    """The check could not run (nothing was captured)."""


@dataclass
class Mail:
    id: str
    subject: str
    sender: str
    received: datetime | None = None
    body: str = ""
    # F-041: whether it has files (None: the listing does not say), and the
    # files when the listing carries them
    has_files: bool | None = None
    files: list[MailFile] | None = None


@dataclass
class Outcome:
    """One mail's result: ``captured``, ``queued`` (waits for review,
    F-039), ``skipped`` or ``failed``."""

    status: str
    subject: str
    detail: str = ""
    kind: str | None = None
    at: str = ""


@dataclass
class CheckResult:
    captured: int = 0
    queued: int = 0  # waiting for review (F-039)
    skipped: int = 0
    failed: int = 0
    outcomes: list[Outcome] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "captured": self.captured,
            "queued": self.queued,
            "skipped": self.skipped,
            "failed": self.failed,
            "outcomes": [asdict(o) for o in self.outcomes],
        }


# -- where mail is read ------------------------------------


def source(home: Path, cfg: FathomConfig | None = None) -> dict[str, Any] | None:
    """Where mail is read from: the dummy mailbox in dummy mode, else
    ``mail_capture.source`` (any MCP server in ``mcp.json``)."""
    from fathom.core import dummy

    if dummy.enabled():
        return dict(DUMMY_SPEC)
    cfg = cfg or load_config(Path(home))
    return cfg.mail_capture.source.spec() if cfg.mail_capture.source else None


def source_label(spec: dict[str, Any] | None) -> str | None:
    """Where mail is read from, in words, for the Settings screen."""
    if spec is None:
        return None
    if spec["server"] == DUMMY_SERVER:
        return "the dummy mailbox (dummy mode)"
    return f"MCP server {spec['server']}, tool {spec['tool']}"


def tag_word(tag: str) -> str:
    """The searchable word in the tag: ``[fathom]`` -> ``fathom``."""
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]*", tag)
    return max(words, key=len) if words else ""


def _fill(value: Any, values: dict[str, str]) -> Any:
    if isinstance(value, str):
        return re.sub(r"\{(\w+)\}", lambda m: values.get(m[1], m[0]), value)
    if isinstance(value, list):
        return [_fill(v, values) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, values) for k, v in value.items()}
    return value


def call_args(spec: dict[str, Any], tag: str, since: datetime) -> dict[str, Any]:
    """The tool's arguments: ``{word}`` is the tag's word, ``{since}`` the day
    (YYYY-MM-DD) and ``{since_iso}`` the UTC time to look back to."""
    values = {
        "word": tag_word(tag),
        "since": since.date().isoformat(),
        "since_slash": since.date().strftime("%Y/%m/%d"),
        "since_iso": since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    return _fill(dict(spec.get("args") or {}), values)


def _pick(item: Any, path: str) -> Any:
    """``from.address`` out of nested mappings; None if absent."""
    for part in path.split("."):
        if not isinstance(item, dict):
            return None
        item = item.get(part)
    return item


def html_text(markup: str) -> str:
    """The readable text of a mail body (HTML or plain)."""
    import html

    if "<" in markup and ">" in markup:
        markup = _DROP_RE.sub(" ", markup)
        markup = _BREAK_RE.sub("\n", markup)
        markup = _TAG_RE.sub(" ", markup)
    return " ".join(html.unescape(markup).split())


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        at = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return at if at.tzinfo else at.astimezone()


def parse_reply(text: str, spec: dict[str, Any]) -> list[Mail]:
    """The mails in the tool's reply (JSON); raise ``MailCaptureError``."""
    if text.startswith("Error:"):
        raise MailCaptureError(text.removeprefix("Error:").strip())
    try:
        data = json.loads(text)
    except ValueError:
        raise MailCaptureError("the mail server's reply is not JSON") from None
    items = _pick(data, spec["items"]) if spec["items"] != "." else data
    if not isinstance(items, list):
        raise MailCaptureError(
            f"the mail server's reply has no list at {spec['items']!r}"
        )
    out: list[Mail] = []
    for item in items:
        mid, subject = _pick(item, spec["id"]), _pick(item, spec["subject"])
        if not isinstance(mid, str) or not mid or not isinstance(subject, str):
            continue
        sender = _pick(item, spec["from"])
        body = _pick(item, spec["body"]) if spec.get("body") else None
        has_files, files = from_item(item, spec)
        out.append(
            Mail(
                id=mid,
                subject=subject,
                sender=address(sender),
                received=_when(_pick(item, spec["received"]))
                if spec.get("received")
                else None,
                body=html_text(body) if isinstance(body, str) else "",
                has_files=has_files,
                files=files,
            )
        )
    return out


# -- which mails, and what they say ------------------------------------------------


def address(value: Any) -> str:
    """The email address in ``a@b``, ``Ana <a@b>`` or ``{"address": "a@b"}``,
    lower case; "" if there is none."""
    if isinstance(value, dict):
        value = value.get("address") or value.get("email") or ""
    if not isinstance(value, str):
        return ""
    m = _ADDRESS_RE.search(value)
    return m[0].lower() if m else ""


def senders(cfg: FathomConfig) -> set[str]:
    """The safe senders: the only addresses a capture is taken from."""
    return {s.strip().lower() for s in cfg.mail_capture.safe_senders if s.strip()}


# Typed tags (F-040): the word before the tag's closing bracket names the kind.
TYPES: dict[str, str] = {
    "task": "task",
    "todo": "task",
    "to-do": "task",
    "idea": "idea",
    "note": "note",
    "log": "log",
    "worklog": "log",
    "decision": "decision",
    "event": "event",  # F-038: waits for you, then goes to the calendar
    "meeting": "event",
}
# The prefix quick capture reads for each kind (``todo:`` makes a to-do).
_TYPE_PREFIX = {
    "task": "todo",
    "idea": "idea",
    "note": "note",
    "log": "log",
    "decision": "decision",
    "event": "event",
}
# A prefix in the text that says the same kind again, dropped after a typed tag.
_SAME_KIND_RE = {
    "task": re.compile(r"(?i)^(?:todo|to-do|task)\s*[:\-]\s*"),
    "idea": re.compile(r"(?i)^idea\s*[:\-]\s*"),
    "note": re.compile(r"(?i)^note\s*[:\-]\s*"),
    "log": re.compile(r"(?i)^(?:log|worklog)\s*[:\-]\s*"),
    "decision": re.compile(r"(?i)^decision(?:\s*:|\s+-\s)\s*"),
    "event": re.compile(r"(?i)^(?:event|meeting)\s*:\s*"),
}
_CLOSERS = "])}>"


@dataclass
class TagMatch:
    """Where the tag is in a subject, and the kind a typed tag names.

    ``kind`` is None for the plain tag, a key of ``_TYPE_PREFIX`` for a typed
    one, and ``word`` keeps what was typed (an unknown word leaves ``kind``
    None and ``unknown`` True)."""

    start: int
    end: int
    kind: str | None = None
    word: str = ""
    unknown: bool = False


def typed_tags(tag: str) -> dict[str, str] | None:
    """The typed forms of the tag, ``{"task": "[fathom task]", ...}``, or
    None when the tag has no closing bracket to put the word before."""
    if len(tag) < 2 or tag[-1] not in _CLOSERS:
        return None
    return {kind: f"{tag[:-1]} {kind}{tag[-1]}" for kind in _TYPE_PREFIX}


def _typed_re(tag: str) -> re.Pattern[str] | None:
    if len(tag) < 2 or tag[-1] not in _CLOSERS:
        return None
    return re.compile(
        re.escape(tag[:-1])
        + r"\s+(?P<w>[A-Za-z][A-Za-z-]{0,19})\s*"
        + re.escape(tag[-1]),
        re.IGNORECASE,
    )


def find_tag(subject: str, tag: str) -> TagMatch | None:
    """The first plain or known typed tag in the subject, in any case; else
    the first typed tag with an unknown word (marked ``unknown``); None if
    none. An unknown one never hides a real tag after it (``[Fathom Labs]
    … [fathom] call the bank``)."""
    found: list[TagMatch] = []
    at = subject.casefold().find(tag.casefold())
    if at >= 0:
        found.append(TagMatch(at, at + len(tag)))
    rx = _typed_re(tag)
    for m in rx.finditer(subject) if rx else ():
        word = m["w"].lower()
        kind = TYPES.get(word)
        found.append(TagMatch(m.start(), m.end(), kind, word, unknown=kind is None))
    known = [t for t in found if not t.unknown]
    pick = known or found
    return min(pick, key=lambda t: t.start) if pick else None


def has_tag(subject: str, tag: str) -> bool:
    """The plain tag or a typed tag Fathom knows. A bracketed tag with an
    unknown word (``[Fathom Labs]`` from a colleague) is not one, so the
    inbox routine still handles such mails."""
    found = find_tag(subject, tag)
    return found is not None and not found.unknown


def _wanted(mail: Mail, tag: str, own: set[str]) -> bool:
    """Taken by this check: a tagged mail, or a typed tag with an unknown word
    from a safe sender (skipped with the reason, so a typo shows)."""
    found = find_tag(mail.subject, tag)
    if found is None:
        return False
    return not found.unknown or mail.sender in own


def capture_text(mail: Mail, tag: str) -> str:
    """What to capture: the subject without the tag (and RE:/FW:), the body
    after it for a note or an idea, or the body alone when the subject is
    only the tag. A typed tag puts its kind's prefix in front (``todo:``,
    ``note:``, ``idea:``, ``log:``), so it wins over whatever the text says."""
    found = find_tag(mail.subject, tag)
    subject = (
        mail.subject
        if found is None
        else mail.subject[: found.start] + " " + mail.subject[found.end :]
    )
    subject = " ".join(_REPLY_PREFIX_RE.sub("", subject.strip()).split())
    subject = subject.strip(" -:|")
    body = mail.body[:MAX_BODY].strip()
    kind = found.kind if found else None
    if kind is None:
        if not subject:
            return body[:MAX_TEXT]
        if body and re.match(r"(?i)\s*(note|idea)\s*[:\-]", subject):
            return f"{subject} — {body}"[:MAX_TEXT]
        return subject[:MAX_TEXT]
    subject = _SAME_KIND_RE[kind].sub("", subject, count=1)
    if not subject:
        text = " ".join(body.split())
    elif body and kind in ("note", "idea"):
        text = f"{subject} — {body}"
    else:
        text = subject
    if not text:
        return ""
    return f"{_TYPE_PREFIX[kind]}: {text}"[:MAX_TEXT]


def _hash(mail_id: str) -> str:
    return hashlib.sha256(mail_id.encode("utf-8")).hexdigest()[:24]


# -- state ----------------------------------------------------------------------


def _path(home: Path) -> Path:
    return Path(home) / STATE_FILE


def load_state(home: Path) -> dict[str, Any]:
    path = _path(home)
    empty: dict[str, Any] = {"seen": [], "last_check": None, "results": []}
    if not path.exists():
        return empty
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("%s is unreadable; starting again", STATE_FILE)
        return empty
    if not isinstance(data, dict):
        return empty
    seen = data.get("seen")
    results = data.get("results")
    return {
        "seen": [s for s in seen if isinstance(s, str)]
        if isinstance(seen, list)
        else [],
        "last_check": data.get("last_check")
        if isinstance(data.get("last_check"), str)
        else None,
        "results": [r for r in results if isinstance(r, dict)]
        if isinstance(results, list)
        else [],
    }


def save_state(home: Path, state: dict[str, Any]) -> None:
    path = _path(home)
    state = {
        "seen": state["seen"][-STATE_LIMIT:],
        "last_check": state["last_check"],
        "results": state["results"][:RESULTS_KEPT],
    }
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".mail-capture.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


# -- the dummy mailbox --------------------------------------------------------------


def _dummy_path(home: Path) -> Path:
    return Path(home) / DUMMY_FILE


def read_dummy(home: Path) -> str:
    """The dummy mailbox as the mail tool would answer: ``{"mails": [...]}``."""
    path = _dummy_path(home)
    if not path.is_file():
        return json.dumps({"mails": []})
    return path.read_text(encoding="utf-8")


def dummy_count(home: Path) -> int:
    """How many mails the dummy mailbox holds (0 if it is unreadable)."""
    try:
        box = json.loads(read_dummy(home)).get("mails")
    except (OSError, ValueError, AttributeError):
        return 0
    return len(box) if isinstance(box, list) else 0


def send_dummy(
    home: Path,
    subject: str,
    sender: str,
    body: str = "",
    now: datetime | None = None,
    files: list[tuple[str, bytes]] | None = None,
) -> dict[str, Any]:
    """Put a mail in the dummy mailbox, as if it had just arrived, with
    ``files`` (name, bytes) attached (F-041)."""
    subject = " ".join(subject.split())[:300]
    sender = address(sender)
    if not subject:
        raise MailCaptureError("the mail needs a subject")
    if not sender:
        raise MailCaptureError("give the sender's email address (--from)")
    now = now or datetime.now().astimezone()
    try:
        box = json.loads(read_dummy(home)).get("mails")
    except (ValueError, AttributeError):
        box = None
    box = box if isinstance(box, list) else []
    mail = {
        "id": f"dummy-{secrets.token_hex(8)}",
        "subject": subject,
        "from": sender,
        "received": now.isoformat(timespec="seconds"),
        "body": body[: MAX_BODY * 2],
    }
    attached = []
    for n, (name, data) in enumerate(files or []):
        if len(data) > DUMMY_FILE_LIMIT:
            raise MailCaptureError(
                f"{name} is larger than {DUMMY_FILE_LIMIT // (1024 * 1024)} MB "
                "(the dummy mailbox keeps small files only)"
            )
        attached.append(
            {
                "id": f"att-{n}",
                "name": Path(name).name[:200] or "file",
                "size": len(data),
                "inline": False,
                "bytes": base64.b64encode(data).decode("ascii"),
            }
        )
    if attached:
        mail["attachments"] = attached  # pyright: ignore[reportArgumentType] (mixed-value dummy mail record)
    box = [*box, mail][-DUMMY_KEEP:]
    path = _dummy_path(home)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".dummy-mailbox.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"mails": box}, fh, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    return mail


# -- the check --------------------------------------------------------------------


@contextlib.contextmanager
def _one_at_a_time(home: Path) -> Any:
    """One check at a time across processes (the schedule, Check now, the
    CLI), so two checks never capture the same mail twice."""
    path = Path(home) / ".mail-capture.lock"
    with path.open("a") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise MailCaptureError(
                "a check is already running; try again in a minute"
            ) from None
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def fetch(home: Path, cfg: FathomConfig, spec: dict[str, Any], since: datetime) -> str:
    """The tool's raw reply, through an MCP hub of Fathom's own."""
    from fathom.core.doctor import open_hub

    with open_hub(home, cfg) as hub:
        return hub.call_full(
            spec["server"],
            spec["tool"],
            call_args(spec, cfg.mail_capture.tag, since),
            max_chars=MAX_REPLY_CHARS,
        )


def _known_server(home: Path, name: str) -> bool:
    """Whether ``mcp.json`` has a server called ``name`` (True if unreadable:
    the hub then says what is wrong)."""
    from fathom.core.mcp_config import load_mcp_config

    try:
        return name in load_mcp_config(home)
    except Exception:  # noqa: BLE001 - a broken mcp.json is reported by the hub
        return True


def _ready(home: Path) -> tuple[FathomConfig, dict[str, Any], set[str]]:
    """``(config, the mail tool, safe senders)``; raise if not ready."""
    cfg = load_config(home)
    spec = source(home, cfg)
    if spec is None:
        raise MailCaptureError(NO_SOURCE)
    own = senders(cfg)
    if spec["server"] == DUMMY_SERVER:
        own.add(DUMMY_SENDER)
    if not own:
        raise MailCaptureError(
            "no safe senders: add your own addresses under Settings → "
            "Integrations → Capture from email (mail_capture.safe_senders)"
        )
    return cfg, spec, own


def _since(home: Path, cfg: FathomConfig, now: datetime) -> datetime:
    last = _when(load_state(home)["last_check"])
    # A day of overlap: a mail can arrive in the index late.
    if last:
        return last - timedelta(days=1)
    return now - timedelta(days=cfg.mail_capture.first_days)


def fetch_new(home: Path, now: datetime | None = None) -> str:
    """Ask the mail server for the tagged mails since the last check: the
    tool's reply, for ``run_check(reply=...)``. Holds no lock (the web UI
    calls it before taking the vault, since a mail server can be slow)."""
    home = Path(home)
    now = now or datetime.now().astimezone()
    cfg, spec, _ = _ready(home)
    if spec["server"] == DUMMY_SERVER:
        return read_dummy(home)
    if not _known_server(home, spec["server"]):
        raise MailCaptureError(
            f"no MCP server named {spec['server']!r} in mcp.json: add it under "
            "Settings → MCP servers, or pick another under Capture from email"
        )
    if blocked(home, spec["server"], spec["tool"]):
        raise MailCaptureError(
            f"{spec['server']}/{spec['tool']} is set to Block in Settings → MCP servers"
        )
    return fetch(home, cfg, spec, _since(home, cfg, now))


def run_check(
    home: Path,
    *,
    now: datetime | None = None,
    reply: str | None = None,
    dry_run: bool = False,
) -> CheckResult:
    """Check the mailbox once and capture every new tagged mail from a safe
    sender.

    ``reply`` is the mail tool's reply when the caller fetched it already
    (``fetch_new``; tests pass their own). ``dry_run`` captures and
    remembers nothing. Raises ``MailCaptureError`` when the check cannot run."""
    home = Path(home)
    now = now or datetime.now().astimezone()
    cfg, spec, own = _ready(home)
    if reply is None:
        reply = fetch_new(home, now)
    with _one_at_a_time(home):
        return _check(home, cfg, spec, own, now, reply, dry_run)


def _check(
    home: Path,
    cfg: FathomConfig,
    spec: dict[str, Any],
    own: set[str],
    now: datetime,
    reply: str,
    dry_run: bool,
) -> CheckResult:
    mc = cfg.mail_capture
    state = load_state(home)
    mails = parse_reply(reply, spec)
    seen = set(state["seen"])
    vault = Vault(cfg.vault)
    fresh = [m for m in mails if _hash(m.id) not in seen and _wanted(m, mc.tag, own)]
    fresh.sort(key=lambda m: m.received or now)
    with contextlib.ExitStack() as stack:
        files = _files(home, cfg, spec, stack) if mc.attachments else None
        result = _each(home, vault, fresh, mc, own, now, dry_run, files, state)
    if not dry_run:
        state["last_check"] = _next_mark(state["last_check"], now, fresh, result)
        # A check that ran clears the note of one that could not.
        earlier = [r for r in state["results"] if r.get("subject") != CHECK_FAILED]
        state["results"] = [asdict(o) for o in reversed(result.outcomes)] + earlier
        save_state(home, state)
    return result


def _next_mark(
    last: str | None, now: datetime, fresh: list[Any], result: CheckResult
) -> str | None:
    """Where the next check starts looking (less a day of overlap): now,
    unless a mail was left for later (past the per-check cut, or failed and
    to be tried again). Then it is the oldest such mail's arrival, so the
    next check still fetches it; with no arrival time, the mark stays."""
    # outcomes follow fresh[:MAX_MESSAGES] in order
    failed = [m for m, o in zip(fresh, result.outcomes) if o.status == "failed"]
    left = fresh[MAX_MESSAGES:] + failed
    if not left:
        return now.isoformat(timespec="seconds")
    if any(m.received is None for m in left):
        return last
    oldest = min(m.received for m in left)
    return min(oldest, now).isoformat(timespec="seconds")


def _files(
    home: Path, cfg: FathomConfig, spec: dict[str, Any], stack: contextlib.ExitStack
) -> Any:
    """``mail -> Kept``: a mail's files, through one MCP hub opened on first
    use (F-041)."""
    from fathom.core import mail_files

    hub: list[Any] = []

    def call(server: str, tool: str, args: dict[str, Any], max_chars: int) -> str:
        if not hub:
            hub.append(stack.enter_context(_open_hub(home, cfg)))
        return hub[0].call_full(server, tool, args, max_chars=max_chars)

    mc = cfg.mail_capture
    max_bytes = mc.attachment_max_mb * 1024 * 1024

    def files(mail: Mail) -> Kept:
        return mail_files.gather(
            home,
            spec,
            mail.id,
            mail.files,
            mail.has_files,
            mc.attachment_types,
            max_bytes,
            None if spec["server"] == DUMMY_SERVER else call,
            lambda server, tool: blocked(home, server, tool),
        )

    return files


def _open_hub(home: Path, cfg: FathomConfig) -> Any:
    from fathom.core.doctor import open_hub

    return open_hub(home, cfg)


def _each(
    home: Path,
    vault: Vault,
    fresh: list[Mail],
    mc: Any,
    own: set[str],
    now: datetime,
    dry_run: bool,
    files: Any,
    state: dict[str, Any],
) -> CheckResult:
    result = CheckResult()
    for mail in fresh[:MAX_MESSAGES]:
        outcome = _one(home, vault, mail, mc.tag, own, now, dry_run, mc.review, files)
        result.outcomes.append(outcome)
        if outcome.status == "captured":
            result.captured += 1
        elif outcome.status == "queued":
            result.queued += 1
        elif outcome.status == "skipped":
            result.skipped += 1
        else:
            result.failed += 1
        if outcome.status != "failed":  # a failed one is tried again next time
            state["seen"].append(_hash(mail.id))
    return result


def _one(
    home: Path,
    vault: Vault,
    mail: Mail,
    tag: str,
    own: set[str],
    now: datetime,
    dry_run: bool,
    review: bool = False,
    files: Any = None,
) -> Outcome:
    at = (mail.received or now).astimezone().isoformat(timespec="minutes")
    subject = mail.subject[:120]
    if mail.sender not in own:
        return Outcome(
            "skipped",
            subject,
            f"from {mail.sender or 'an unknown sender'}, not a safe sender",
            at=at,
        )
    found = find_tag(mail.subject, tag)
    if found is not None and found.unknown:
        kinds = ", ".join(_TYPE_PREFIX)
        return Outcome(
            "skipped",
            subject,
            f"unknown kind {found.word!r} in the tag: use one of {kinds}",
            at=at,
        )
    text = capture_text(mail, tag)
    if not text.strip():
        return Outcome("skipped", subject, "nothing to capture", at=at)
    from fathom.core import mail_events

    event = mail_events.is_event(text)
    if dry_run:
        if review or event:
            return Outcome(
                "queued", subject, f"would wait for review: {text[:120]}", at=at
            )
        return Outcome("captured", subject, f"would capture: {text[:120]}", at=at)
    # "tomorrow" counts from when the mail arrived (never from the future).
    written = min(mail.received or now, now).astimezone().replace(tzinfo=None)
    if event:  # F-038: writes to the calendar, so it always waits for the owner
        review = True
    kept = files(mail) if files is not None and not event else Kept([], [])
    if review:  # F-039: it waits in Waiting for you until the owner answers
        from fathom.core.capture_review import QueueFull, enqueue

        try:
            item = enqueue(
                home, text, mail.subject, mail.sender, written, files=kept.files
            )
        except QueueFull as e:
            return Outcome("failed", subject, str(e), at=at)
        except Exception as e:  # noqa: BLE001 - one mail must not stop the others
            log.warning("queueing a mail for review failed: %s", type(e).__name__)
            return Outcome("failed", subject, f"{type(e).__name__}: {e}", at=at)
        return Outcome(
            "queued",
            subject,
            f"waiting for review ({item.id}): {text[:120]}"
            + files_note(len(kept.files), kept.notes, "held"),
            at=at,
        )
    from fathom.core import mail_files

    notes = list(kept.notes)
    try:
        with vault.lock():  # the files and the capture, one after the other
            stems, more = mail_files.keep(
                home, vault, kept.files, text, mail.sender, written.date()
            )
            notes += more
            cap = add_capture(
                vault, mail_files.with_links(text, stems), now=written, source="email"
            )
    except ValueError as e:
        return Outcome("failed", subject, str(e), at=at)
    except Exception as e:  # noqa: BLE001 - one mail must not stop the others
        log.warning("capturing a mail failed: %s", type(e).__name__)
        return Outcome("failed", subject, f"{type(e).__name__}: {e}", at=at)
    label = {"todo": "to-do", "note": "note", "log": "worklog", "decision": "decision"}[
        cap.kind
    ]
    return Outcome(
        "captured",
        subject,
        f"{label}: {cap.text[:120]}" + files_note(len(stems), notes, "kept"),
        cap.kind,
        at,
    )



# -- the schedule --------------------------------------------------------------------


def wanted_schedule(cfg: Any) -> str | None:
    mc = getattr(cfg, "mail_capture", None)
    if mc is None or not mc.enabled or not mc.schedule:
        return None
    return mc.schedule


def scheduled_check(home: Path) -> None:
    """What the scheduler runs. Never raises; a failure is logged and kept."""
    home = Path(home)
    try:
        r = run_check(home)
    except Exception as e:  # noqa: BLE001 - a schedule must not crash serve
        log.warning("mail capture failed: %s", e)
        with contextlib.suppress(Exception):
            note_failure(home, str(e))
        return
    if r.captured or r.failed:
        log.info("mail capture: %d captured, %d failed", r.captured, r.failed)


def note_failure(home: Path, detail: str) -> None:
    """Keep a check that could not run in the results the Settings screen shows."""
    state = load_state(home)
    now = datetime.now().astimezone().isoformat(timespec="minutes")
    state["results"] = [
        asdict(Outcome("failed", CHECK_FAILED, detail[:300], at=now))
    ] + [r for r in state["results"] if r.get("subject") != CHECK_FAILED]
    save_state(home, state)


def is_capture(subject: Any, cfg: FathomConfig, sender: Any = None) -> bool:
    """For the inbox routine: is this mail one capture from email takes? A
    tagged mail from anyone but a safe sender is not (capture skips it), so
    the inbox still handles it; so is one whose sender the listing left out."""
    mc = cfg.mail_capture
    if not (mc.enabled and isinstance(subject, str) and has_tag(subject, mc.tag)):
        return False
    who = address(sender)
    return bool(who) and who in senders(cfg)
