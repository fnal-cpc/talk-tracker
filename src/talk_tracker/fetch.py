"""HTTP fetching for adapters (PLAN.md §5.1).

* Per-host rate limit (default one request every 2 s), timeouts, retries with backoff
  on network errors, HTTP 429 and 5xx.
* robots.txt is respected, except for public calendar feeds (:mod:`talk_tracker.policy`).
* Optional allowlist of hosts: the scraper refuses hosts not listed in the registry.
* Request/response **stores** on disk:

  - ``record_dir``: every response is written to the store (used by ``talk-tracker capture``
    to produce test fixtures);
  - ``cache_dir``: responses already in the store are served from it, others are fetched
    and added (development cache, ``scrape --cache``);
  - :class:`ReplayFetcher`: serves *only* from a store and fails on unknown URLs (tests).

A store is a directory with ``index.json`` (``{url: {file, status, content_type}}``) and
one body file per URL.

Uses the standard library only.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
import urllib.robotparser
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from . import __version__
from .policy import is_public_calendar_feed

USER_AGENT = f"talk-tracker/{__version__} (+https://github.com/fnal-cpc/talk-tracker)"
REQUEST_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
    "text/calendar;q=0.9,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.8",
}
DEFAULT_DELAY_S = 2.0
DEFAULT_TIMEOUT_S = 30.0
DEFAULT_RETRIES = 3
MAX_BYTES = 20_000_000
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


class FetchError(RuntimeError):
    def __init__(self, url: str, message: str, status: int | None = None):
        self.url = url
        self.status = status
        super().__init__(f"{message}: {url}")


class DomainNotAllowed(FetchError):
    pass


class RobotsDisallowed(FetchError, PermissionError):
    pass


@dataclass(frozen=True)
class Response:
    url: str
    status: int
    body: bytes
    content_type: str = ""

    @property
    def text(self) -> str:
        return self.body.decode(self._charset(), "replace")

    def json(self):
        return json.loads(self.text)

    def _charset(self) -> str:
        for part in self.content_type.split(";"):
            k, _, v = part.strip().partition("=")
            if k.lower() == "charset" and v:
                return v.strip('"')
        return "utf-8"


#: transport(url, headers, timeout) -> (status, body, content_type); raises OSError
Transport = Callable[[str, Mapping[str, str], float], tuple[int, bytes, str]]


def urllib_transport(url: str, headers: Mapping[str, str], timeout: float):
    req = urllib.request.Request(url, headers=dict(headers))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(MAX_BYTES), resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        body = exc.read(MAX_BYTES) if exc.fp else b""
        return exc.code, body, exc.headers.get("Content-Type", "") if exc.headers else ""


def build_url(url: str, params: Mapping[str, object] | None = None) -> str:
    """Append ``params`` (in the given order; lists become repeated keys) to ``url``."""
    if not params:
        return url
    items: list[tuple[str, str]] = []
    for k, v in params.items():
        if v is None:
            continue
        if isinstance(v, list | tuple):
            items.extend((k, str(x)) for x in v)
        else:
            items.append((k, str(v)))
    sep = "&" if urlsplit(url).query else "?"
    return url + sep + urlencode(items)


# --------------------------------------------------------------------------- store


class Store:
    """Directory of recorded responses keyed by URL."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self._index_path = self.root / "index.json"
        self.index: dict[str, dict] = {}
        if self._index_path.is_file():
            self.index = json.loads(self._index_path.read_text(encoding="utf-8"))

    @staticmethod
    def _filename(url: str, content_type: str) -> str:
        ext = ".bin"
        ct = content_type.lower()
        for marker, e in (
            ("calendar", ".ics"),
            ("json", ".json"),
            ("xml", ".xml"),
            ("html", ".html"),
            ("text/plain", ".txt"),
        ):
            if marker in ct:
                ext = e
                break
        return hashlib.sha1(url.encode()).hexdigest()[:16] + ext

    def get(self, url: str) -> Response | None:
        meta = self.index.get(url)
        if meta is None:
            return None
        body = (self.root / meta["file"]).read_bytes()
        return Response(url, meta["status"], body, meta.get("content_type", ""))

    def put(self, resp: Response) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        name = self._filename(resp.url, resp.content_type)
        (self.root / name).write_bytes(resp.body)
        self.index[resp.url] = {
            "file": name,
            "status": resp.status,
            "content_type": resp.content_type,
        }
        self._index_path.write_text(
            json.dumps(self.index, indent=1, sort_keys=True) + "\n", encoding="utf-8"
        )


# --------------------------------------------------------------------------- fetchers


class Fetcher:
    def __init__(
        self,
        allowed_domains: set[str] | frozenset[str] | None = None,
        delay: float = DEFAULT_DELAY_S,
        timeout: float = DEFAULT_TIMEOUT_S,
        retries: int = DEFAULT_RETRIES,
        cache_dir: str | Path | None = None,
        record_dir: str | Path | None = None,
        transport: Transport = urllib_transport,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.allowed_domains = None if allowed_domains is None else frozenset(allowed_domains)
        self.delay = delay
        self.timeout = timeout
        self.retries = retries
        self.cache = Store(cache_dir) if cache_dir else None
        self.record = Store(record_dir) if record_dir else None
        self.transport = transport
        self.sleep = sleep
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self.requests = 0  # network requests made (for run logs)

    # -- policy ------------------------------------------------------------------
    def check_domain(self, url: str) -> None:
        host = (urlsplit(url).hostname or "").lower()
        if self.allowed_domains is not None and host not in self.allowed_domains:
            raise DomainNotAllowed(url, f"host {host!r} is not in the registry allowlist")

    def allowed_by_robots(self, url: str) -> bool:
        if is_public_calendar_feed(url):
            return True  # documented exception, PLAN.md §0.8
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            rp: urllib.robotparser.RobotFileParser | None = urllib.robotparser.RobotFileParser()
            try:
                status, body, _ = self._send(origin + "/robots.txt")
                lines = body.decode("utf-8", "replace").splitlines() if status == 200 else []
                rp.parse(lines)
            except OSError:
                rp = None  # unreachable robots.txt: permissive, as browsers are
            self._robots[origin] = rp
        rp = self._robots[origin]
        return True if rp is None else rp.can_fetch(USER_AGENT, url)

    # -- network -----------------------------------------------------------------
    def _wait(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            dt = time.monotonic() - last
            if dt < self.delay:
                self.sleep(self.delay - dt)
        self._last[host] = time.monotonic()

    def _send(self, url: str) -> tuple[int, bytes, str]:
        self._wait(urlsplit(url).netloc)
        self.requests += 1
        return self.transport(url, REQUEST_HEADERS, self.timeout)

    def request(self, url: str, params: Mapping[str, object] | None = None) -> Response:
        """Fetch ``url``; returns any HTTP status. Raises :class:`FetchError` only for
        policy refusals and network failures that persist after retries."""
        url = build_url(url, params)
        if self.cache is not None and (hit := self.cache.get(url)) is not None:
            return hit
        self.check_domain(url)
        if not self.allowed_by_robots(url):
            raise RobotsDisallowed(url, "robots.txt disallows")
        attempt = 0
        while True:
            try:
                status, body, ctype = self._send(url)
            except OSError as exc:
                if attempt >= self.retries:
                    raise FetchError(url, f"network error ({type(exc).__name__}: {exc})") from exc
            else:
                if status not in RETRY_STATUS or attempt >= self.retries:
                    resp = Response(url, status, body, ctype)
                    for store in (self.cache, self.record):
                        if store is not None and status < 400:
                            store.put(resp)
                    return resp
            attempt += 1
            self.sleep(min(60.0, self.delay * 2**attempt))

    def get(self, url: str, params: Mapping[str, object] | None = None) -> Response:
        """Like :meth:`request` but raises :class:`FetchError` on HTTP status >= 400."""
        resp = self.request(url, params)
        if resp.status >= 400:
            raise FetchError(resp.url, f"HTTP {resp.status}", status=resp.status)
        return resp


class ReplayFetcher:
    """Serves responses from a :class:`Store` only (offline tests)."""

    def __init__(self, store_dir: str | Path):
        self.store = Store(store_dir)
        self.requests = 0

    def request(self, url: str, params: Mapping[str, object] | None = None) -> Response:
        url = build_url(url, params)
        resp = self.store.get(url)
        if resp is None:
            raise FetchError(url, "not in fixture store")
        return resp

    def get(self, url: str, params: Mapping[str, object] | None = None) -> Response:
        resp = self.request(url, params)
        if resp.status >= 400:
            raise FetchError(resp.url, f"HTTP {resp.status}", status=resp.status)
        return resp
