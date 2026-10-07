from __future__ import annotations

import pytest

from talk_tracker.fetch import (
    DomainNotAllowed,
    Fetcher,
    FetchError,
    ReplayFetcher,
    Response,
    RobotsDisallowed,
    Store,
    build_url,
)

GCAL = "https://calendar.google.com/calendar/ical/x%40group.calendar.google.com/public/basic.ics"


class FakeTransport:
    """Scripted responses: {url: [response, ...]} consumed in order; robots.txt -> 404."""

    def __init__(self, script=None, robots=None):
        self.script = {k: list(v) for k, v in (script or {}).items()}
        self.robots = robots or {}
        self.calls = []

    def __call__(self, url, headers, timeout):
        self.calls.append(url)
        assert "talk-tracker" in headers["User-Agent"]
        if url.endswith("/robots.txt"):
            host = url.split("/")[2]
            if host in self.robots:
                return 200, self.robots[host].encode(), "text/plain"
            return 404, b"", "text/html"
        queue = self.script.get(url)
        if not queue:
            raise AssertionError(f"unexpected request {url}")
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _fetcher(transport, **kw):
    kw.setdefault("allowed_domains", {"a.example.org", "calendar.google.com"})
    return Fetcher(delay=0, transport=transport, sleep=lambda s: None, **kw)


def test_build_url():
    assert build_url("https://a.example.org/x", {"b": 1, "c": None, "t": ["u", "v"]}) == (
        "https://a.example.org/x?b=1&t=u&t=v"
    )
    assert build_url("https://a.example.org/x?y=1", {"z": "2 3"}) == (
        "https://a.example.org/x?y=1&z=2+3"
    )


def test_get_ok_and_text_charset():
    t = FakeTransport(
        {"https://a.example.org/e": [(200, "é".encode("latin-1"), "text/html; charset=ISO-8859-1")]}
    )
    r = _fetcher(t).get("https://a.example.org/e")
    assert r.text == "é"


def test_domain_allowlist():
    with pytest.raises(DomainNotAllowed):
        _fetcher(FakeTransport()).get("https://evil.example.net/x")


def test_robots_disallow_and_public_feed_exception():
    robots = {
        "a.example.org": "User-agent: *\nDisallow: /private\n",
        "calendar.google.com": "User-agent: *\nDisallow: /calendar/\n",
    }
    t = FakeTransport({GCAL: [(200, b"BEGIN:VCALENDAR", "text/calendar")]}, robots)
    f = _fetcher(t)
    with pytest.raises(RobotsDisallowed):
        f.get("https://a.example.org/private/page")
    assert f.get(GCAL).body.startswith(b"BEGIN")
    assert "https://calendar.google.com/robots.txt" not in t.calls


def test_retries_then_success():
    url = "https://a.example.org/e"
    t = FakeTransport({url: [(503, b"", ""), OSError("reset"), (200, b"ok", "text/plain")]})
    assert _fetcher(t).get(url).body == b"ok"


def test_retries_exhausted():
    url = "https://a.example.org/e"
    t = FakeTransport({url: [(503, b"", "")] * 4})
    with pytest.raises(FetchError) as exc:
        _fetcher(t, retries=3).get(url)
    assert exc.value.status == 503
    t = FakeTransport({url: [OSError("down")] * 2})
    with pytest.raises(FetchError, match="network error"):
        _fetcher(t, retries=1).get(url)


def test_http_404_not_retried():
    url = "https://a.example.org/missing"
    t = FakeTransport({url: [(404, b"", "")]})
    f = _fetcher(t)
    assert f.request(url).status == 404
    with pytest.raises(FetchError):
        _fetcher(FakeTransport({url: [(404, b"", "")]})).get(url)


def test_record_cache_and_replay(tmp_path):
    url = "https://a.example.org/api"
    t = FakeTransport({url + "?q=1": [(200, b'{"a": 1}', "application/json")]})
    _fetcher(t, record_dir=tmp_path / "rec", cache_dir=tmp_path / "cache").get(url, {"q": 1})
    # cache hit: no further network
    t2 = FakeTransport()
    f2 = _fetcher(t2, cache_dir=tmp_path / "cache")
    assert f2.get(url, {"q": 1}).json() == {"a": 1}
    assert t2.calls == [] and f2.requests == 0
    # replay
    rf = ReplayFetcher(tmp_path / "rec")
    assert rf.get(url, {"q": 1}).json() == {"a": 1}
    with pytest.raises(FetchError, match="not in fixture store"):
        rf.get(url, {"q": 2})
    store = Store(tmp_path / "rec")
    (meta,) = store.index.values()
    assert meta["file"].endswith(".json")


def test_error_responses_are_not_stored(tmp_path):
    url = "https://a.example.org/x"
    t = FakeTransport({url: [(404, b"no", "text/html")]})
    _fetcher(t, record_dir=tmp_path).request(url)
    assert Store(tmp_path).index == {}


def test_response_json():
    assert Response("u", 200, b"[1]", "application/json").json() == [1]
