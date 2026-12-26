"""The web clipper (F-032): a web page saved as a source, with no model call.

``clip`` fetches a page and saves its readable text as a Markdown source in
``raw/web/<date>-<slug>.md`` (frontmatter: title, the address, the day it was
clipped), in one commit. The librarian files it into the wiki like any other
source (``fathom clip URL`` asks it at once; ``--no-ingest`` leaves it for
later; the web UI's Capture → Web page has a button for it).

The page is untrusted text. Only ``http`` and ``https`` addresses are
fetched, every hop of a redirect is checked again, and an address that is
(or resolves to) a private, loopback or link-local network is refused unless
the owner allows it (``clip.allow_private`` in ``config.yaml``), so a link in
a page cannot make Fathom read the owner's own network. The name is looked up
once per hop and the fetch connects to the address that was checked, so a
name cannot answer a public address for the check and a private one for the
fetch (DNS rebinding). Through a proxy (``HTTPS_PROXY``) the proxy looks the
name up and connects, so there is nothing to pin on this side. Sizes and time are
capped, and wiki links and generated-block markers in the text are broken so
the source cannot pose as part of a wiki page. A page that holds a known
secret value is refused, since the vault is a git repository.
"""

from __future__ import annotations

import html
import ipaddress
import re
import socket
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from slugify import slugify

from fathom.core.attachments import _decode, read_text
from fathom.core.vault import Vault

MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 5
TIMEOUT_S = 20.0
MAX_TITLE = 200
FOLDER = "raw/web"
USER_AGENT = "Fathom-clipper/1"

_TITLE_RE = re.compile(r"<title\b[^>]*>(.*?)</title\s*>", re.IGNORECASE | re.DOTALL)
_H1_RE = re.compile(r"<h1\b[^>]*>(.*?)</h1\s*>", re.IGNORECASE | re.DOTALL)
_MAIN_RE = re.compile(
    r"<(article|main)\b[^>]*>(.*?)</\1\s*>", re.IGNORECASE | re.DOTALL
)
_CHROME_RE = re.compile(
    r"<(nav|header|footer|aside|form|noscript|svg|template)\b.*?</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_HEADING_RE = re.compile(r"<h([1-6])\b[^>]*>(.*?)</h\1\s*>", re.IGNORECASE | re.DOTALL)
_LI_RE = re.compile(r"<li\b[^>]*>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]*>")


class ClipError(ValueError):
    """A page that cannot be clipped; the message is safe to show."""


@dataclass
class Clipped:
    path: str  # vault-relative
    title: str
    url: str  # the address the page came from, after redirects
    chars: int
    commit: str | None

    def as_json(self) -> dict[str, object]:
        return {
            "path": self.path,
            "title": self.title,
            "url": self.url,
            "chars": self.chars,
            "commit": self.commit,
        }


def _addresses(host: str, resolve: Callable[[str], list[str]]) -> list:
    """The addresses ``host`` is (an IP literal) or resolves to."""
    try:
        return [ipaddress.ip_address(host.strip("[]"))]
    except ValueError:
        try:
            return [ipaddress.ip_address(a) for a in resolve(host)]
        except (OSError, ValueError) as e:
            raise ClipError(f"cannot find the address {host}") from e


def _resolve(host: str) -> list[str]:
    """The addresses of ``host`` in the order the system prefers them."""
    out: dict[str, None] = {}
    for info in socket.getaddrinfo(host, None):
        out[str(info[4][0])] = None
    return list(out)


def _checked(
    url: str,
    allow_private: bool,
    resolve: Callable[[str], list[str]],
    proxied: bool = False,
) -> tuple[str, list[str]]:
    """``(url, addresses)``: the addresses the name was checked against, in
    the system's order (empty for an IP literal, and when the owner allows
    private addresses and a proxy connects: then nothing is looked up
    here), else ``ClipError``. The name is looked up once."""
    url = (url or "").strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ClipError("give an http:// or https:// address")
    if parts.username or parts.password:
        raise ClipError("addresses with a user name or password are not clipped")
    host = parts.hostname
    try:
        ipaddress.ip_address(host.strip("[]"))
        literal = True
    except ValueError:
        literal = False
    if allow_private and proxied and not literal:
        return url, []
    addrs = _addresses(host, resolve)
    if not addrs:
        raise ClipError(f"cannot find the address {host}")
    if not allow_private and any(not a.is_global for a in addrs):
        raise ClipError(
            f"{host} is on a private network; set clip.allow_private "
            "in config.yaml to clip from it"
        )
    return url, [] if literal else [str(a) for a in addrs]


def check_url(
    url: str,
    allow_private: bool = False,
    resolve: Callable[[str], list[str]] = _resolve,
) -> str:
    """``url`` if Fathom may fetch it, else ``ClipError``."""
    return _checked(url, allow_private, resolve)[0]


def _ascii_host(url: str) -> str:
    """The URL's host as it goes on the wire (IDNA, ``xn--`` for a
    non-ASCII name)."""
    try:
        return httpx.URL(url).raw_host.decode("ascii")
    except (UnicodeError, httpx.InvalidURL) as e:
        raise ClipError("the address has a name that cannot be used") from e


def pinned_request(url: str, address: str | None) -> tuple[str, dict, dict]:
    """``(url to fetch, headers, extensions)`` that connect to ``address``,
    the one Fathom checked, while asking for the page by its name.

    Without this the HTTP client would look the name up again when it
    connects, and a name that answered a public address for the check could
    answer a private one for the fetch (DNS rebinding). The request goes to
    the checked IP; the ``Host`` header keeps the name, and for https the TLS
    name (SNI) and the certificate check keep it too (httpcore's
    ``sni_hostname`` extension). A non-ASCII name is sent in its IDNA form."""
    if address is None:
        return url, {}, {}
    parts = urlsplit(url)
    host = _ascii_host(url)
    ip = ipaddress.ip_address(address)
    netloc = f"[{ip}]" if ip.version == 6 else str(ip)
    if parts.port is not None:
        netloc += f":{parts.port}"
    target = parts._replace(netloc=netloc).geturl()
    shown = host if parts.port is None else f"{host}:{parts.port}"
    extensions = {"sni_hostname": host} if parts.scheme == "https" else {}
    return target, {"Host": shown}, extensions


def _proxied(url: str) -> bool:
    """True when the environment sends ``url`` through a proxy (as httpx
    does with ``trust_env``). The proxy then looks the name up itself, so
    there is no address to pin, and a pinned IP would fail its TLS check."""
    parts = urlsplit(url)
    proxies = urllib.request.getproxies_environment()
    if not (proxies.get(parts.scheme) or proxies.get("all")):
        return False
    return not urllib.request.proxy_bypass_environment(parts.hostname or "", proxies)  # pyright: ignore[reportAttributeAccessIssue] (stdlib helper missing from typeshed)


def _new_client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT_S, headers={"User-Agent": USER_AGENT})


def fetch(
    url: str,
    *,
    allow_private: bool = False,
    client: httpx.Client | None = None,
    resolve: Callable[[str], list[str]] = _resolve,
) -> tuple[str, str, bytes]:
    """``(final url, content type, body)``; redirects are followed by hand so
    each address is checked, and each request connects to an address that
    was checked (``pinned_request``), trying the next one when it cannot
    connect (an IPv6 address on a network without IPv6). Each hop gets its
    own connection: a pooled one would carry the previous name's TLS check."""
    for _ in range(MAX_REDIRECTS + 1):
        proxied = client is None and _proxied(url)
        url, addresses = _checked(url, allow_private, resolve, proxied)
        if proxied:
            addresses = []  # the proxy connects; see _proxied
        hop = client or _new_client()
        try:
            r = _send(hop, url, addresses or [None])  # pyright: ignore[reportArgumentType] (None: connect by name)
            try:
                if r.is_redirect and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    continue
                if r.status_code >= 400:
                    raise ClipError(f"the site answered {r.status_code}")
                body = bytearray()
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise ClipError("the page is larger than 5 MB")
                ctype = r.headers.get("content-type", "").split(";")[0].strip()
                return url, ctype.lower(), bytes(body)
            except httpx.HTTPError as e:
                raise ClipError(f"cannot fetch the page ({type(e).__name__})") from e
            finally:
                r.close()
        finally:
            if client is None:
                hop.close()
    raise ClipError("too many redirects")


def _send(
    client: httpx.Client, url: str, addresses: list[str | None]
) -> httpx.Response:
    """Send the GET to the first checked address that answers."""
    last: Exception | None = None
    for address in addresses:
        target, headers, extensions = pinned_request(url, address)
        try:
            request = client.build_request(
                "GET", target, headers=headers, extensions=extensions
            )
            return client.send(request, stream=True, follow_redirects=False)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            last = e  # try the next checked address
        except httpx.HTTPError as e:
            raise ClipError(f"cannot fetch the page ({type(e).__name__})") from e
    raise ClipError(f"cannot fetch the page ({type(last).__name__})") from last


def _plain(fragment: str) -> str:
    return " ".join(html.unescape(_TAG_RE.sub(" ", fragment)).split())


def readable(markup: str) -> tuple[str, str]:
    """``(title, text)`` of an HTML page: the article (or main) part when
    there is one, without scripts, menus, headers and footers; headings
    kept as Markdown headings and list items as bullets."""
    m = _TITLE_RE.search(markup) or _H1_RE.search(markup)
    title = _plain(m.group(1)) if m else ""
    markup = re.sub(
        r"<(script|style)\b.*?</\1\s*>", " ", markup, flags=re.IGNORECASE | re.DOTALL
    )
    main = _MAIN_RE.search(markup)
    body = main.group(2) if main else markup
    body = _CHROME_RE.sub(" ", body)
    body = _HEADING_RE.sub(
        lambda h: f"\n\n{'#' * (int(h.group(1)) + 1)} {_plain(h.group(2))}\n\n", body
    )
    body = _LI_RE.sub("\n- ", body)
    body = re.sub(
        r"<(?:br|/p|p|/div|/li|/tr|/ul|/ol|/blockquote)\b[^>]*>",
        "\n",
        body,
        flags=re.IGNORECASE,
    )
    text = html.unescape(_TAG_RE.sub(" ", body))
    lines = [" ".join(line.split()) for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return title, text


def defang(text: str) -> str:
    """Break wiki links and block markers, so the source stays a quote."""
    text = text.replace("[[", "[\u200b[").replace("]]", "]\u200b]")
    return text.replace("<!--", "<\u200b!--").replace("-->", "--\u200b>")


def _yaml(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def to_source(url: str, ctype: str, body: bytes, today: date) -> tuple[str, str]:
    """``(title, markdown)`` for a fetched page."""
    if ctype in ("text/html", "application/xhtml+xml", ""):
        title, text = readable(_decode(body))
    elif ctype == "application/pdf":
        text, why = read_text(body, ".pdf")
        if why:
            raise ClipError(why)
        title = ""
    elif ctype.startswith("text/"):
        text, title = _decode(body).strip(), ""
    else:
        raise ClipError(f"Fathom does not clip {ctype} pages")
    if not text.strip():
        raise ClipError("the page holds no text")
    host = urlsplit(url).hostname or "page"
    title = " ".join(title.split())[:MAX_TITLE] or host
    md = (
        "---\n"
        "type: web-clip\n"
        f"title: {_yaml(title)}\n"
        f"source: {_yaml(url)}\n"
        f"clipped: {today.isoformat()}\n"
        "---\n"
        f"# {defang(title)}\n\n"
        f"Clipped from <{url}> on {today.isoformat()}.\n\n"
        f"{defang(text)}\n"
    )
    return title, md


def _unique(folder: Path, stem: str) -> Path:
    p = folder / f"{stem}.md"
    n = 2
    while p.exists():
        p = folder / f"{stem}-{n}.md"
        n += 1
    return p


def clip(
    vault: Vault,
    url: str,
    *,
    today: date | None = None,
    allow_private: bool = False,
    secret_values: list[str] | None = None,
    client: httpx.Client | None = None,
    resolve: Callable[[str], list[str]] = _resolve,
    on_wait: Callable[[], None] | None = None,
) -> Clipped:
    """Fetch ``url`` and save it as a source in ``raw/web/`` (one commit)."""
    today = today or date.today()
    final, ctype, body = fetch(
        url, allow_private=allow_private, client=client, resolve=resolve
    )
    title, md = to_source(final, ctype, body, today)
    if any(v in md for v in (secret_values or []) if len(v) >= 6):
        raise ClipError("the page holds one of your secret values; not saved")
    folder = vault.root / FOLDER
    with vault.lock(on_wait=on_wait):
        vault.commit_owner_edits()  # the owner's own edits keep their commit
        folder.mkdir(parents=True, exist_ok=True)
        stem = f"{today.isoformat()}-{slugify(title, max_length=60) or 'page'}"
        dest = _unique(folder, stem)
        dest.write_text(md, encoding="utf-8")
        rel = dest.relative_to(vault.root).as_posix()
        commit = vault.commit(f"fathom: clipped {title[:60]}")
    return Clipped(path=rel, title=title, url=final, chars=len(md), commit=commit)


def ingest_request(rel: str) -> str:
    """The prompt of the agent turn that files a clipped page."""
    return f"ingest {rel}"
