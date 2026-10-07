"""Adapter interface and shared helpers (PLAN.md §5.2).

An adapter turns one registry :class:`~talk_tracker.models.Series` into
:class:`~talk_tracker.models.RawEvent` objects whose start lies in ``[start, end)``.
Adapters never return an empty list to signal failure: they raise :class:`AdapterError`.

Parameters understood by every adapter (in ``series.params``):

``include_pattern`` / ``exclude_pattern``
    Regular expressions (case-insensitive) matched against
    ``label + title + speaker`` of each event; applied after fetching. Use them when one
    source mixes several series (e.g. a department calendar).
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import date, datetime, time, timedelta
from typing import Any, ClassVar, Protocol
from zoneinfo import ZoneInfo

from ..fetch import FetchError, Response
from ..models import ABSTRACT_MAX, RawEvent, Series


class AdapterError(RuntimeError):
    """An adapter failed for one series. Recorded in the run log; never swallowed."""

    def __init__(self, series_id: str, message: str):
        self.series_id = series_id
        super().__init__(f"{series_id}: {message}")


class NotConfigured(AdapterError):
    """The series' adapter parameters are incomplete (e.g. html selectors not written yet)."""


class FetcherLike(Protocol):
    def get(self, url: str, params: dict[str, Any] | None = None) -> Response: ...

    def request(self, url: str, params: dict[str, Any] | None = None) -> Response: ...


class Adapter:
    name: ClassVar[str]
    required_params: ClassVar[tuple[str, ...]] = ()

    def __init__(self, fetcher: FetcherLike):
        self.fetcher = fetcher

    # -- to implement ---------------------------------------------------------------
    def fetch_raw(
        self, series: Series, start: datetime, end: datetime, tz: ZoneInfo
    ) -> list[RawEvent]:
        raise NotImplementedError

    # -- public ---------------------------------------------------------------------
    def fetch(self, series: Series, start: datetime, end: datetime, tz: ZoneInfo) -> list[RawEvent]:
        if start.tzinfo is None or end.tzinfo is None:
            raise ValueError("start and end must be timezone-aware")
        missing = [p for p in self.required_params if p not in series.params]
        if missing:
            raise NotConfigured(series.id, f"missing params for {self.name}: {', '.join(missing)}")
        try:
            events = self.fetch_raw(series, start, end, tz)
        except FetchError as exc:
            raise AdapterError(series.id, str(exc)) from exc
        except AdapterError:
            raise
        except (ValueError, KeyError, TypeError) as exc:
            raise AdapterError(series.id, f"cannot parse response: {exc!r}") from exc
        events = [e for e in events if start <= e.start < end]
        return apply_filters(series, events)

    def error(self, series: Series, message: str) -> AdapterError:
        return AdapterError(series.id, message)


def apply_filters(series: Series, events: list[RawEvent]) -> list[RawEvent]:
    inc = series.params.get("include_pattern")
    exc = series.params.get("exclude_pattern")
    if not inc and not exc:
        return events
    out = []
    for e in events:
        hay = " ".join(x for x in (e.label, e.title, e.speaker_raw) if x)
        if inc and not re.search(inc, hay, re.I):
            continue
        if exc and re.search(exc, hay, re.I):
            continue
        out.append(e)
    return out


# --------------------------------------------------------------------------- helpers

_WS = re.compile(r"\s+")


def clean_text(text: str | None) -> str | None:
    """Unescape HTML entities, drop tags, collapse whitespace; ``None`` if empty."""
    if text is None:
        return None
    if "<" in text and ">" in text:
        from bs4 import BeautifulSoup

        text = BeautifulSoup(text, "html.parser").get_text(" ")
    text = _WS.sub(" ", html_lib.unescape(text)).strip()
    return text or None


def truncate(text: str | None, n: int = ABSTRACT_MAX) -> str | None:
    if text is None or len(text) <= n:
        return text
    return text[: n - 1].rstrip() + "…"


def localize(value: datetime | date, tz: ZoneInfo) -> tuple[datetime, bool]:
    """Return an aware datetime and whether the value was a bare date (all-day)."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=tz), False
        return value, False
    return datetime.combine(value, time(0), tzinfo=tz), True


def day_before(dt: datetime) -> date:
    """Inclusive end date for APIs whose ``to``/``end`` is a date and inclusive."""
    return (dt - timedelta(microseconds=1)).date()
