"""Static HTML listings scraped with CSS selectors configured per series.

params::

    list_url: https://.../events            # required
    item: "div.event"                       # CSS selector of one listing entry (required)
    fields:                                 # selectors relative to the item
      title: "h3"                           #   "css" -> text, "css@attr" -> attribute,
      date: ".date"                         #   "." -> the item itself
      time: ".time"                         # optional; else taken from the date text
      speaker: ".speaker"
      affiliation: ".affiliation"
      label: ".series"                      # per-entry series name (mixed listings)
      link: "a@href"
      abstract: ".abstract"
    patterns:                               # optional regex per field, applied to the
      date: "^(\\w+ \\d+)"                     #   selected text; group 1 (or the match) is
                                            #   kept; no match -> field empty
    date_format: "%B %d, %Y"                # optional strptime format; default: tolerant parse
    default_time: "15:30"                   # optional, for listings that omit the time
    next: "a.next@href"                     # optional pagination link
    max_pages: 1                            # pages to follow (default 1)
    pages: [https://..., ...]               # optional extra fixed pages (e.g. archives)

``list_url`` and ``pages`` may contain ``{year}`` and ``{month:02d}``: such a URL is
requested once for every calendar month that overlaps the window (month views).
A date field holding an ISO 8601 date-time (e.g. ``time@datetime``) is used as is.

Dates without a year get the year that puts them inside (or closest to) the requested
window. Entries without a parseable date are skipped; if no entry parses, the adapter
fails rather than returning nothing.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag
from dateutil import parser as dtparser

from ..models import RawEvent, Series
from .base import Adapter, NotConfigured, clean_text, truncate

_ATTR = re.compile(r"^(?P<css>.*?)@(?P<attr>[A-Za-z_][\w:-]*)$")
_YEAR = re.compile(r"\b(19|20)\d{2}\b")
_TIME = re.compile(
    r"\b(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*"
    r"(?:(?:[-–—]|to)\s*\d{1,2}(?::\d{2})?\s*)?"
    r"(?P<ap>[ap])\.?\s?m\b\.?",
    re.I,
)
#: timezone words that dateutil cannot interpret (the series timezone is used instead)
_TZ_WORDS = re.compile(r"\b(?:[ECMP][SD]?T|UTC|GMT|US/[A-Za-z_]+|America/[A-Za-z_]+)\b")
_TIME24 = re.compile(r"\b(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)\b")


def select(item: Tag, spec: str | None) -> str | None:
    """Evaluate a field selector ("css", "css@attr" or ".") against ``item``."""
    if not spec:
        return None
    m = _ATTR.match(spec)
    css, attr = (m.group("css"), m.group("attr")) if m else (spec, None)
    el = item if css.strip() in ("", ".") else item.select_one(css)
    if el is None:
        return None
    if attr:
        val = el.get(attr)
        return " ".join(val) if isinstance(val, list) else val
    return el.get_text(" ", strip=True) or None


def parse_time(text: str) -> tuple[time | None, str]:
    """Find a clock time in ``text``; return it and the text with the time removed."""
    m = _TIME.search(text)
    if m:
        h, mins = int(m.group("h")), int(m.group("m") or 0)
        pm = m.group("ap").lower() == "p"
        if h == 12:
            h = 0
        if pm:
            h += 12
        if h < 24 and mins < 60:
            return time(h, mins), (text[: m.start()] + " " + text[m.end() :])
    m = _TIME24.search(text)
    if m:
        return time(int(m.group("h")), int(m.group("m"))), (
            text[: m.start()] + " " + text[m.end() :]
        )
    return None, text


def parse_date(text: str, window: tuple[datetime, datetime], fmt: str | None = None) -> date:
    """Parse a date; infer a missing year from the window. Raises ValueError."""
    text = re.sub(r"[|•·,]+", " ", text)
    text = _TZ_WORDS.sub(" ", text).strip()
    if fmt:
        return datetime.strptime(text, fmt).date()
    if _YEAR.search(text):
        return dtparser.parse(text, fuzzy=True).date()
    start, end = window
    mid = start + (end - start) / 2
    candidates = []
    for year in range(start.year - 1, end.year + 2):
        try:
            d = dtparser.parse(text, fuzzy=True, default=datetime(year, 1, 1)).date()
        except (ValueError, OverflowError):
            continue
        candidates.append(d)
    if not candidates:
        raise ValueError(f"no date in {text!r}")
    inside = [d for d in candidates if start.date() <= d <= end.date()]
    pool = inside or candidates
    return min(pool, key=lambda d: abs(datetime.combine(d, time(12)) - mid.replace(tzinfo=None)))


_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")


def parse_iso(text: str) -> datetime | None:
    text = text.strip()
    if not _ISO.match(text):
        return None
    try:
        return dtparser.isoparse(text)
    except ValueError:
        return None


def extract(text: str | None, pattern: str | None) -> str | None:
    """Apply an optional field regex: group 1 if present, else the whole match."""
    if text is None or not pattern:
        return text
    m = re.search(pattern, text, re.I | re.S)
    if not m:
        return None
    return (m.group(1) if m.groups() else m.group(0)).strip() or None


def expand_months(template: str, start: datetime, end: datetime, tz: ZoneInfo) -> list[str]:
    """Expand ``{year}``/``{month...}`` placeholders into one URL per month in the window."""
    if "{year" not in template and "{month" not in template:
        return [template]
    s, e = start.astimezone(tz), end.astimezone(tz)
    y, m, urls = s.year, s.month, []
    while (y, m) <= (e.year, e.month):
        if (y, m) != (e.year, e.month) or e.day > 1 or e.time() != time(0):
            urls.append(template.format(year=y, month=m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return urls


class HtmlAdapter(Adapter):
    name = "html"
    required_params = ("list_url",)

    def fetch_raw(self, series: Series, start: datetime, end: datetime, tz: ZoneInfo):
        p = series.params
        if not p.get("item") or not (p.get("fields") or {}).get("date"):
            raise NotConfigured(
                series.id, "html selectors not configured yet (params.item and params.fields.date)"
            )
        self._default_time = p.get("default_time")
        fields: dict = p["fields"]
        patterns: dict = p.get("patterns") or {}
        pages = [
            u
            for t in [p["list_url"], *p.get("pages", [])]
            for u in expand_months(t, start, end, tz)
        ]
        max_pages = int(p.get("max_pages", 1))
        seen_urls: set[str] = set()
        out: list[RawEvent] = []
        items_total = parsed = 0
        queue = list(pages)
        followed = 0
        while queue:
            url = queue.pop(0)
            if url in seen_urls:
                continue
            seen_urls.add(url)
            soup = BeautifulSoup(self.fetcher.get(url).text, "html.parser")
            for item in soup.select(p["item"]):
                items_total += 1
                ev = self._event(
                    series, item, fields, patterns, url, (start, end), tz, p.get("date_format")
                )
                if ev is not None:
                    parsed += 1
                    out.append(ev)
            nxt = select(soup, p.get("next")) if p.get("next") else None
            followed += 1
            if nxt and followed < max_pages:
                queue.append(urljoin(url, nxt))
        if items_total == 0:
            raise self.error(
                series, f"selector {p['item']!r} matched nothing (page layout changed?)"
            )
        if parsed == 0:
            raise self.error(series, f"{items_total} entries found but no date could be parsed")
        return out

    def _event(self, series, item, fields, patterns, page_url, window, tz, fmt) -> RawEvent | None:
        def get(name: str) -> str | None:
            return extract(select(item, fields.get(name)), patterns.get(name))

        date_text = get("date")
        if not date_text:
            return None
        iso = parse_iso(date_text)
        if iso is not None:
            start = iso.astimezone(tz) if iso.tzinfo else iso.replace(tzinfo=tz)
            t = start.time()
        else:
            time_text = get("time") or ""
            t, rest = parse_time(f"{time_text} {date_text}" if time_text else date_text)
            try:
                d = parse_date(rest, window, fmt)
            except (ValueError, OverflowError):
                return None
            if t is None and self._default_time:
                t = time.fromisoformat(self._default_time)
            start = datetime.combine(d, t or time(0), tzinfo=tz)
        speaker = get("speaker")
        aff = get("affiliation")
        if speaker and aff:
            speaker = f"{speaker} ({aff})"
        link = get("link")
        title = clean_text(get("title")) or clean_text(speaker) or "(untitled)"
        return RawEvent(
            series_id=series.id,
            start=start,
            end=None,
            all_day=t is None,
            title=title,
            speaker_raw=clean_text(speaker),
            abstract=truncate(clean_text(get("abstract"))),
            url=urljoin(page_url, link) if link else page_url,
            label=clean_text(get("label")),
            cancelled=bool(re.search(r"\bcancel", title, re.I)),
        )


__all__ = [
    "HtmlAdapter",
    "expand_months",
    "extract",
    "parse_date",
    "parse_iso",
    "parse_time",
    "select",
]
