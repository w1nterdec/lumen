"""Server-side page fetch + text extraction, read-only (Phase 3, plan p9).

Public pages only: no cookies, no login state, no JavaScript, no
form submission. The fetcher:

- accepts http/https only;
- refuses private/reserved/loopback IPs unless
  ``browser_allow_private`` is set (dev/test stub servers);
- honours robots.txt best-effort — a Disallow matching the path
  refuses the fetch with a clear error; if robots.txt itself cannot
  be fetched the fetch is allowed (fail-open, documented);
- caps the response at ``browser_max_bytes`` (default 1 MB) and the
  whole request at ``browser_timeout_seconds``;
- strips <script>/<style>/nav-ish markup and returns title + plain
  text (stdlib html.parser only — no extra dependency).

This is NOT a browser: pages that need JavaScript to render return
whatever static HTML the server sent, and the caller is told so by
the (possibly short) extracted text.
"""
import html as html_mod
import ipaddress
import re
import socket
import urllib.parse
import urllib.robotparser
from dataclasses import dataclass
from html.parser import HTMLParser

import httpx

from .config import settings


class BrowserError(Exception):
    """The fetch was refused or failed — the caller gets the reason."""


@dataclass
class FetchedPage:
    url: str
    title: str
    text: str
    truncated: bool


_SKIP_TAGS = {"script", "style", "noscript", "svg"}  # NOTE: "head" is
# NOT skipped — <title> lives there and must still be read; <style>
# and <script> inside <head> are skipped individually.


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self._in_title = False
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
        elif tag == "title":
            self._in_title = True
        elif tag in ("p", "div", "section", "article", "li", "h1", "h2", "h3", "h4", "br"):
            self._chunks.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._skip_depth:
            return
        if self._in_title:
            self.title += data
        else:
            self._chunks.append(data)


def _check_public_url(url: str) -> urllib.parse.ParseResult:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise BrowserError(f"only http/https URLs are supported, got scheme {parsed.scheme!r}")
    host = parsed.hostname
    if not host:
        raise BrowserError("URL has no host")
    if not settings.browser_allow_private:
        try:
            infos = socket.getaddrinfo(host, None)
        except socket.gaierror as exc:
            raise BrowserError(f"cannot resolve {host}: {exc}") from exc
        for _family, _type, _proto, _canon, sockaddr in infos:
            try:
                ip = ipaddress.ip_address(sockaddr[0])
            except ValueError:
                continue
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise BrowserError(f"refusing non-public address for {host} ({ip})")
    return parsed


def _robots_allows(url: str) -> bool:
    """Best-effort robots check. Any failure to fetch/parse robots.txt
    allows the fetch (documented fail-open); an explicit Disallow blocks it."""
    parsed = urllib.parse.urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(robots_url)
        rp.read()
        return rp.can_fetch(settings.browser_user_agent, url)
    except Exception:
        return True


def extract_text(html_text: str) -> tuple[str, str]:
    parser = _TextExtractor()
    parser.feed(html_text)
    parser.close()
    text = html_mod.unescape("".join(parser._chunks))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return parser.title.strip(), text


async def fetch_page(url: str) -> FetchedPage:
    parsed = _check_public_url(url)
    if not _robots_allows(url):
        raise BrowserError(f"robots.txt disallows fetching {url}")
    async with httpx.AsyncClient(
        timeout=settings.browser_timeout_seconds, trust_env=False,
        headers={"User-Agent": settings.browser_user_agent},
        follow_redirects=True, max_redirects=5,
    ) as client:
        try:
            async with client.stream("GET", url) as resp:
                if resp.status_code != 200:
                    raise BrowserError(f"upstream answered HTTP {resp.status_code} for {url}")
                content_type = resp.headers.get("content-type", "")
                if "text/html" not in content_type and "text/plain" not in content_type and content_type:
                    raise BrowserError(f"unsupported content-type {content_type!r} (only HTML/text)")
                body = b""
                truncated = False
                async for chunk in resp.aiter_bytes():
                    if len(body) + len(chunk) > settings.browser_max_bytes:
                        body += chunk[: settings.browser_max_bytes - len(body)]
                        truncated = True
                        break
                    body += chunk
        except httpx.HTTPError as exc:
            raise BrowserError(f"fetch failed for {url}: {exc}") from exc
    html_text = body.decode("utf-8", errors="replace")
    title, text = extract_text(html_text)
    return FetchedPage(url=str(parsed.geturl()), title=title, text=text, truncated=truncated)


def fetch_page_sync(url: str) -> FetchedPage:
    """Synchronous wrapper for the task engine (which runs in sync
    code, sometimes inside a running event loop — ``asyncio.run``
    would fail there). The fetch always runs on its own thread with
    a fresh event loop, so it works from sync and async callers alike.
    """
    import asyncio
    import threading

    result: dict = {}

    def _target():
        try:
            result["page"] = asyncio.run(fetch_page(url))
        except Exception as exc:  # noqa: BLE001 — re-raised below
            result["error"] = exc

    thread = threading.Thread(target=_target, daemon=True)
    thread.start()
    thread.join(timeout=settings.browser_timeout_seconds + 10)
    if thread.is_alive():
        raise BrowserError(f"fetch timed out for {url}")
    if "error" in result:
        raise result["error"]
    return result["page"]
