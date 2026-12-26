from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from datetime import datetime, timezone
import hashlib
import ipaddress
import socket
from urllib.request import Request, urlopen
from urllib.parse import urlparse


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self.in_title = False
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "title":
            self.in_title = True
        if tag.lower() in {"script", "style", "noscript", "svg"}:
            self.skip_depth += 1

    def handle_endtag(self, tag):
        if tag.lower() == "title":
            self.in_title = False
        if tag.lower() in {"script", "style", "noscript", "svg"} and self.skip_depth:
            self.skip_depth -= 1

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        if not self.skip_depth and data.strip():
            self.parts.append(data.strip())

    @property
    def title(self) -> str:
        return " ".join(self.title_parts).strip()

    @property
    def text(self) -> str:
        return " ".join(self.parts).strip()


@dataclass
class PageContent:
    url: str
    title: str
    text: str
    content_type: str = "text/html"
    error: str | None = None
    retrieved_at: str = ""
    content_hash: str = ""


def html_to_text(html: str) -> tuple[str, str]:
    parser = _TextParser()
    parser.feed(html)
    return parser.title, parser.text


class PageFetcher:
    def __init__(self, timeout: int = 20, max_bytes: int = 1_000_000):
        self.timeout = timeout
        self.max_bytes = max_bytes
        self._cache: dict[str, PageContent] = {}

    def fetch(self, url: str) -> PageContent:
        if url in self._cache:
            return self._cache[url]
        if not url.startswith(("http://", "https://")):
            page = PageContent(url, "", "", error="unsupported_url")
            self._cache[url] = page
            return page
        if not self._is_public_url(url):
            page = PageContent(url, "", "", error="blocked_private_or_local_url")
            self._cache[url] = page
            return page
        try:
            request = Request(url, headers={"User-Agent": "searchforge/0.6"})
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read(self.max_bytes)
                content_type = response.headers.get_content_type()
            text = raw.decode("utf-8", errors="replace")
            if content_type == "text/html" or "<html" in text[:500].lower():
                title, body = html_to_text(text)
            else:
                title, body = "", text
            page = PageContent(
                url, title, body, content_type=content_type,
                retrieved_at=datetime.now(timezone.utc).isoformat(),
                content_hash=hashlib.sha256(raw).hexdigest(),
            )
            self._cache[url] = page
            return page
        except Exception as exc:  # network errors are evidence metadata, not fatal runs
            page = PageContent(url, "", "", error=f"{type(exc).__name__}: {exc}")
            self._cache[url] = page
            return page

    @staticmethod
    def _is_public_url(url: str) -> bool:
        host = urlparse(url).hostname
        if not host or host.lower() in {"localhost", "localhost.localdomain"}:
            return False
        try:
            addresses = socket.getaddrinfo(host, None)
            for address in addresses:
                ip = ipaddress.ip_address(address[4][0])
                if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                    return False
        except (socket.gaierror, ValueError):
            return False
        return True
