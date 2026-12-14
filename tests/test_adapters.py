"""Adapter tests on synthetic fixtures (fictional names, example.org hosts).

Live-captured fixtures for the registry series are tested in test_live_fixtures.py.
"""

from __future__ import annotations

import json
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from talk_tracker.adapters import AdapterError, get_adapter
from talk_tracker.adapters.html import (
    expand_months,
    extract,
    parse_date,
    parse_iso,
    parse_time,
    select,
)
from talk_tracker.adapters.localist import slug
from talk_tracker.fetch import FetchError, Response, build_url
from talk_tracker.models import Series

from .conftest import FIXTURES

A = FIXTURES / "adapters"
NY = ZoneInfo("America/New_York")
CHI = ZoneInfo("America/Chicago")
START = datetime(2026, 9, 1, tzinfo=NY)
END = datetime(2027, 1, 1, tzinfo=NY)


class DictFetcher:
    """Serves exact URLs (built with params) from a dict; records requests."""

    def __init__(self, pages: dict[str, bytes | tuple[int, bytes]]):
        self.pages = pages
        self.calls: list[str] = []

    def request(self, url, params=None):
        url = build_url(url, params)
        self.calls.append(url)
        if url not in self.pages:
            raise FetchError(url, "not in test pages")
        val = self.pages[url]
        status, body = val if isinstance(val, tuple) else (200, val)
        return Response(url, status, body, "")

    def get(self, url, params=None):
        r = self.request(url, params)
        if r.status >= 400:
            raise FetchError(url, f"HTTP {r.status}", r.status)
        return r


def series(adapter, params, **kw):
    return Series(
        id=kw.pop("id", "x-series"),
        name="S",
        type=kw.pop("type", "colloquium"),
        url="https://www.example.org/",
        adapter=adapter,
        params=params,
        domains=["www.example.org"],
        **kw,
    )


def run(adapter, params, pages, start=START, end=END, tz=NY):
    f = DictFetcher(pages)
    return get_adapter(adapter, f).fetch(series(adapter, params), start, end, tz), f


# --------------------------------------------------------------------------- ical


def test_ical():
    url = "https://www.example.org/c.ics"
    evs, _ = run("ical", {"ics_url": url}, {url: (A / "colloquium.ics").read_bytes()})
    by_title = {e.title: e for e in evs}
    talk = by_title["Jane Q. Example (Example U): Dark matter in dwarf galaxies"]
    assert talk.start == datetime(2026, 9, 14, 16, tzinfo=NY)
    assert talk.abstract == "An abstract with & entities."
    assert talk.url == "https://www.example.org/colloquium/1" and talk.location == "Room 1"
    assert by_title["CANCELLED: Tom Placeholder"].cancelled
    assert by_title["Department retreat"].all_day
    floating = by_title["Floating time talk"]
    assert floating.start.tzinfo == NY and floating.start.hour == 15
    assert sum(e.title == "Lunch talk" for e in evs) == 3  # RRULE expanded
    assert "Out of window" not in by_title


def test_ical_window_placeholders():
    template = "https://www.example.org/live/ical/start_date/{start}/end_date/{end}"
    url = "https://www.example.org/live/ical/start_date/2026-09-01/end_date/2026-12-31"
    evs, f = run("ical", {"ics_url": template}, {url: (A / "colloquium.ics").read_bytes()})
    assert f.calls == [url]  # END is exclusive (2027-01-01); the feed's end is inclusive
    assert evs


def test_ical_not_calendar():
    url = "https://www.example.org/c.ics"
    with pytest.raises(AdapterError, match="not an iCalendar"):
        run("ical", {"ics_url": url}, {url: b"<html>login</html>"})


def test_missing_params():
    with pytest.raises(AdapterError, match="missing params for ical: ics_url"):
        run("ical", {}, {})


def test_fetch_error_wrapped():
    with pytest.raises(AdapterError, match="not in test pages"):
        run("ical", {"ics_url": "https://www.example.org/none.ics"}, {})


def test_include_exclude_patterns():
    url = "https://www.example.org/c.ics"
    body = (A / "colloquium.ics").read_bytes()
    evs, _ = run(
        "ical",
        {"ics_url": url, "include_pattern": "example|lunch", "exclude_pattern": "lunch"},
        {url: body},
    )
    assert [e.title for e in evs] == ["Jane Q. Example (Example U): Dark matter in dwarf galaxies"]


# --------------------------------------------------------------------------- indico

INDICO = {
    "count": 2,
    "results": [
        {
            "id": 101,
            "title": "Wine &amp; Cheese: Neutrinos",
            "startDate": {"date": "2026-09-11", "time": "15:30:00", "tz": "America/Chicago"},
            "endDate": {"date": "2026-09-11", "time": "16:30:00", "tz": "America/Chicago"},
            "url": "https://indico.example.com/event/101/",
            "description": "<p>Abstract</p>",
            "chairs": [
                {
                    "fullName": "Example, Jane",
                    "first_name": "Jane",
                    "last_name": "Example",
                    "affiliation": "Example U",
                }
            ],
            "roomFullname": "One West",
            "category": "JETP",
        },
        {"id": 102, "title": "No date"},
    ],
}


def test_indico():
    url = "https://indico.example.com/export/categ/7.json?from=2026-09-01&to=2026-12-31&order=start"
    evs, f = run(
        "indico",
        {"base_url": "https://indico.example.com", "category": 7},
        {url: json.dumps(INDICO).encode()},
    )
    (e,) = evs
    assert e.title == "Wine & Cheese: Neutrinos"
    assert e.speaker_raw == "Jane Example (Example U)"
    assert e.start == datetime(2026, 9, 11, 15, 30, tzinfo=CHI)
    assert e.label == "JETP" and e.source_uid == "101" and e.abstract == "Abstract"


def test_indico_meeting_contribution_speakers():
    url = (
        "https://indico.example.com/export/categ/7.json"
        "?from=2026-09-01&to=2026-12-31&order=start&detail=contributions"
    )
    meeting = {
        "id": 201,
        "type": "meeting",
        "title": "Measuring things",
        "startDate": {"date": "2026-09-18", "time": "16:00:00", "tz": "America/Chicago"},
        "chairs": [],
        "contributions": [
            {"speakers": [{"first_name": "Tom", "last_name": "Placeholder", "affiliation": ""}]},
            {"speakers": [{"fullName": "Stub, Pat", "affiliation": "Example Lab"}]},
            {"speakers": [{"first_name": "Tom", "last_name": "Placeholder", "affiliation": ""}]},
        ],
    }
    evs, _ = run(
        "indico",
        {"base_url": "https://indico.example.com", "category": 7, "detail": "contributions"},
        {url: json.dumps({"results": [meeting]}).encode()},
    )
    (e,) = evs
    # given-name order; fullName only as a fallback; repeated speakers listed once
    assert e.speaker_raw == "Tom Placeholder; Stub, Pat (Example Lab)"


def test_indico_bad_payload():
    url = "https://indico.example.com/export/categ/7.json?from=2026-09-01&to=2026-12-31&order=start"
    with pytest.raises(AdapterError, match="no 'results'"):
        run(
            "indico",
            {"base_url": "https://indico.example.com", "category": 7},
            {url: b'{"error": "x"}'},
        )


# --------------------------------------------------------------------------- localist


def _localist_page(events, current, total):
    return json.dumps(
        {"events": events, "page": {"current": current, "size": 100, "total": total}}
    ).encode()


def _lev(i, title, start, dept):
    return {
        "event": {
            "id": i,
            "title": title,
            "localist_url": f"https://events.example.org/event/{i}",
            "description_text": "Text",
            "location_name": "Hall",
            "departments": [{"name": dept, "id": 5}],
            "event_instances": [
                {"event_instance": {"id": i * 10, "start": start, "all_day": False}}
            ],
        }
    }


def test_localist_pages_and_department_filter():
    base = "https://events.example.org/api/2/events?start=2026-09-01&end=2026-12-31&pp=100"
    pages = {
        base + "&page=1": _localist_page(
            [
                _lev(
                    1,
                    "Physics Colloquium: Jane Example",
                    "2026-09-30T15:30:00-07:00",
                    "Applied Physics/Physics Colloquium",
                ),
                _lev(2, "Other", "2026-09-30T12:00:00-07:00", "Biology"),
            ],
            1,
            2,
        ),
        base + "&page=2": _localist_page(
            [
                _lev(
                    3,
                    "Physics Colloquium: Tom Placeholder",
                    "2026-10-07T15:30:00-07:00",
                    "Applied Physics/Physics Colloquium",
                )
            ],
            2,
            2,
        ),
    }
    evs, f = run(
        "localist",
        {
            "base_url": "https://events.example.org",
            "department": "applied_physicsphysics_colloquium",
        },
        pages,
    )
    assert [e.title for e in evs] == [
        "Physics Colloquium: Jane Example",
        "Physics Colloquium: Tom Placeholder",
    ]
    assert evs[0].start.utcoffset().total_seconds() == -7 * 3600
    # filter resolution failed (not served) -> client-side filtering over 2 pages
    assert len(f.calls) == 3 and f.calls[0].endswith("/api/2/events/filters")


def test_localist_resolves_department_filter():
    filters = json.dumps(
        {
            "departments": [
                {"id": 77, "name": "Applied Physics/Physics Colloquium"},
                {"id": 5, "name": "Biology"},
            ]
        }
    )
    base = "https://events.example.org/api/2/events?start=2026-09-01&end=2026-12-31&pp=100"
    pages = {
        "https://events.example.org/api/2/events/filters": filters.encode(),
        base + "&type=77&page=1": _localist_page(
            [
                _lev(
                    1,
                    "Physics Colloquium: Jane Example",
                    "2026-09-30T15:30:00-07:00",
                    "Applied Physics/Physics Colloquium",
                )
            ],
            1,
            1,
        ),
    }
    evs, f = run(
        "localist",
        {
            "base_url": "https://events.example.org",
            "department": "applied_physicsphysics_colloquium",
        },
        pages,
    )
    assert len(evs) == 1 and f.calls[-1].endswith("&type=77&page=1")


def test_localist_slug():
    assert slug("Applied Physics/Physics Colloquium") == "applied_physicsphysics_colloquium"


# --------------------------------------------------------------------------- tribe

TRIBE_Q = (
    "https://rpm.example.org/wp-json/tribe/events/v1/events"
    "?start_date=2026-09-01+00%3A00%3A00&end_date=2027-01-01+00%3A00%3A00&per_page=50"
)


def test_tribe():
    ev = {
        "id": 9,
        "title": "Jane Example &#8211; Axion searches",
        "url": "https://rpm.example.org/e/9",
        "description": "<p>Abs</p>",
        "start_date": "2026-10-15 16:00:00",
        "utc_start_date": "2026-10-15 23:00:00",
        "timezone": "America/Los_Angeles",
        "all_day": False,
        "categories": [{"name": "RPM", "slug": "rpm"}],
        "venue": {"venue": "Bldg 50"},
    }
    pages = {TRIBE_Q + "&page=1": json.dumps({"events": [ev], "total_pages": 1}).encode()}
    la = ZoneInfo("America/Los_Angeles")
    evs, _ = run(
        "tribe",
        {"base_url": "https://rpm.example.org"},
        pages,
        start=datetime(2026, 9, 1, tzinfo=la),
        end=datetime(2027, 1, 1, tzinfo=la),
        tz=la,
    )
    (e,) = evs
    assert e.title == "Jane Example – Axion searches"
    assert e.start == datetime(2026, 10, 15, 16, tzinfo=ZoneInfo("America/Los_Angeles"))
    assert e.label == "RPM" and e.location == "Bldg 50"


def test_tribe_empty_window_404():
    body = json.dumps({"code": "tribe_rest_events_archive_page_not_found", "message": "not found"})
    evs, _ = run(
        "tribe",
        {"base_url": "https://rpm.example.org"},
        {TRIBE_Q + "&page=1": (404, body.encode())},
        tz=NY,
    )
    assert evs == []


# --------------------------------------------------------------------------- planitpurple

PP = b"""<?xml version="1.0"?>
<events>
 <event id="555"><title>Colloquium: Jane Example: Dark matter</title>
  <isodate>2026-10-09T16:00:00</isodate><ppurl>https://planitpurple.example.org/event/555</ppurl>
  <description>Abstract text</description><location>Tech L211</location>
  <cancelled>0</cancelled></event>
 <event><title>No iso</title><date>October 16, 2026</date><time>4:00 PM - 5:00 PM</time></event>
</events>"""


def test_planitpurple():
    url = "https://planitpurple.example.org/xmlfeed?cal=3758&days=0&start=09-01-2026&end=12-31-2026"
    evs, _ = run(
        "planitpurple",
        {"base_url": "https://planitpurple.example.org", "cal": 3758},
        {url: PP},
        tz=CHI,
        start=datetime(2026, 9, 1, tzinfo=CHI),
        end=datetime(2027, 1, 1, tzinfo=CHI),
    )
    a, b = evs
    assert a.start == datetime(2026, 10, 9, 16, tzinfo=CHI) and a.source_uid == "555"
    assert a.url.endswith("/event/555") and not a.cancelled
    assert b.start == datetime(2026, 10, 16, 16, tzinfo=CHI)


# --------------------------------------------------------------------------- html

HTML_PARAMS = {
    "list_url": "https://www.example.org/events",
    "item": "article.ev",
    "fields": {
        "date": ".when",
        "label": ".series",
        "speaker": "h3",
        "title": ".title",
        "link": "h3 a@href",
    },
    "next": "a.next@href",
    "max_pages": 2,
}


def test_html_listing():
    pages = {
        "https://www.example.org/events": (A / "listing.html").read_bytes(),
        "https://www.example.org/events?page=2": (A / "listing_p2.html").read_bytes(),
    }
    evs, f = run("html", HTML_PARAMS, pages, tz=CHI)
    assert len(evs) == 3  # "TBA" entry skipped
    a, b, c = evs
    assert a.start == datetime(2026, 9, 9, 15, 30, tzinfo=CHI) and not a.all_day
    assert a.title == "Dark matter in dwarf galaxies" and a.label == "KICP Colloquium"
    assert a.speaker_raw == "Jane Q. Example, Example University"
    assert a.url == "https://www.example.org/events/event/101"
    assert b.title == "Tom Placeholder (Example Lab)"  # no title field: falls back to speaker
    assert c.start == datetime(2026, 12, 2, 15, 30, tzinfo=CHI)
    assert c.url == "https://other.example.org/x"


def test_html_label_filter_and_max_pages():
    pages = {"https://www.example.org/events": (A / "listing.html").read_bytes()}
    params = {**HTML_PARAMS, "max_pages": 1, "include_pattern": "^KICP Seminar"}
    evs, f = run("html", params, pages, tz=CHI)
    assert [e.label for e in evs] == ["KICP Seminar"] and len(f.calls) == 1


def test_html_not_configured():
    with pytest.raises(AdapterError, match="selectors not configured"):
        run("html", {"list_url": "https://www.example.org/events"}, {})


def test_html_layout_changed():
    pages = {"https://www.example.org/events": b"<html><body><p>new layout</p></body></html>"}
    with pytest.raises(AdapterError, match="matched nothing"):
        run("html", {**HTML_PARAMS, "max_pages": 1}, pages, tz=CHI)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Oct 1 | 3:30–4:30 pm", time(15, 30)),
        ("3 p.m.", time(15, 0)),
        ("12:15 PM", time(12, 15)),
        ("12 am", time(0, 0)),
        ("15:30", time(15, 30)),
        ("October 3", None),
    ],
)
def test_parse_time(text, expected):
    assert parse_time(text)[0] == expected


def test_parse_date_year_inference():
    w = (datetime(2026, 11, 1, tzinfo=NY), datetime(2027, 2, 1, tzinfo=NY))
    assert parse_date("Jan 15", w) == date(2027, 1, 15)
    assert parse_date("Nov 20", w) == date(2026, 11, 20)
    assert parse_date("March 3, 2024", w) == date(2024, 3, 3)
    assert parse_date("Tue | 2026-11-03", w) == date(2026, 11, 3)
    assert parse_date("03/11/2026", w, fmt="%d/%m/%Y") == date(2026, 11, 3)
    with pytest.raises(ValueError):
        parse_date("TBA", w)


def test_select_specs():
    from bs4 import BeautifulSoup

    item = BeautifulSoup(
        '<div class="x"><a href="/p" class="l">Link</a> text</div>', "html.parser"
    ).div
    assert select(item, "a@href") == "/p"
    assert select(item, "a") == "Link"
    assert select(item, ".") == "Link text"
    assert select(item, "@class") == "x"
    assert select(item, ".missing") is None


def test_html_patterns_iso_and_default_time():
    page = b"""<html><body>
    <div class="e"><time datetime="2026-10-05T11:00:00-07:00">Mon</time>
      <h3>KICP Seminar - Jane Example</h3></div>
    <div class="e"><p>Visit 10/12/2026 - 10/13/2026</p>
      <h3>A&amp;A Colloquium - Tom Placeholder</h3></div>
    </body></html>"""
    params = {
        "list_url": "https://www.example.org/l",
        "item": "div.e",
        "fields": {"date": "time@datetime", "label": "h3", "speaker": "h3"},
        "patterns": {"label": r"^(.+?)\s+-\s", "speaker": r"\s-\s+(.+)$"},
        "default_time": "15:30",
    }
    evs, _ = run("html", params, {"https://www.example.org/l": page}, tz=CHI)
    (a,) = evs  # second entry has no <time>
    assert a.start == datetime(2026, 10, 5, 13, 0, tzinfo=CHI)  # converted to series zone
    assert a.label == "KICP Seminar" and a.speaker_raw == "Jane Example"
    params["fields"]["date"] = "p"
    params["patterns"]["date"] = r"\d+/\d+/\d{4}\s*-\s*(\d+/\d+/\d{4})"
    evs, _ = run("html", params, {"https://www.example.org/l": page}, tz=CHI)
    (b,) = evs
    assert b.start == datetime(2026, 10, 13, 15, 30, tzinfo=CHI) and b.label == "A&A Colloquium"


def test_html_month_template():
    tmpl = "https://www.example.org/month/{year}-{month:02d}"
    page = b'<div class="e"><span>Oct 6 4pm</span></div>'
    pages = {tmpl.format(year=2026, month=m): page for m in (9, 10, 11, 12)}
    params = {"list_url": tmpl, "item": "div.e", "fields": {"date": "span"}}
    evs, f = run(
        "html",
        params,
        pages,
        start=datetime(2026, 9, 15, tzinfo=NY),
        end=datetime(2026, 12, 1, tzinfo=NY),
    )
    assert len(f.calls) == 3 and f.calls[-1].endswith("2026-11")
    assert {e.start for e in evs} == {datetime(2026, 10, 6, 16, tzinfo=NY)}


def test_html_helpers():
    assert extract("Sep 1, Tuesday 1:10 pm (BCCP)", r"^(\w+ \d+)") == "Sep 1"
    assert extract("abc", r"x") is None and extract("abc", None) == "abc"
    assert parse_iso("2026-11-30T11:00:00-08:00").utcoffset().total_seconds() == -8 * 3600
    assert parse_iso("Nov 30") is None
    w = (datetime(2026, 9, 1, tzinfo=NY), datetime(2026, 12, 1, tzinfo=NY))
    assert parse_date("Monday, November 30, 2026 · 4:00 p.m.–5:00 p.m. PT", w) == date(2026, 11, 30)
    assert parse_date("Dec. 2, 2026, US/Central", w) == date(2026, 12, 2)
    months = expand_months(
        "u/{year}/{month}", datetime(2026, 11, 20, tzinfo=NY), datetime(2027, 1, 1, tzinfo=NY), NY
    )
    assert months == ["u/2026/11", "u/2026/12"]
