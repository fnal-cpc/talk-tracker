"""iCalendar feeds (.ics): Google Calendar, Indico category .ics, Happening @ Michigan,
Caltech calendar CMS, WordPress The Events Calendar ``?ical=1``, ...

params: ``ics_url`` (required).
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events

from ..models import RawEvent, Series
from .base import Adapter, clean_text, localize, truncate


def _text(component, key: str) -> str | None:
    value = component.get(key)
    return clean_text(str(value)) if value is not None else None


class IcalAdapter(Adapter):
    name = "ical"
    required_params = ("ics_url",)

    def fetch_raw(self, series: Series, start: datetime, end: datetime, tz: ZoneInfo):
        resp = self.fetcher.get(series.params["ics_url"])
        if not resp.body.lstrip().startswith(b"BEGIN:VCALENDAR"):
            raise self.error(series, f"not an iCalendar document ({resp.content_type or '?'})")
        return parse_ical(resp.body, series, start, end, tz)


def parse_ical(
    body: bytes, series: Series, start: datetime, end: datetime, tz: ZoneInfo
) -> list[RawEvent]:
    cal = icalendar.Calendar.from_ical(body)
    out = []
    for ev in recurring_ical_events.of(cal).between(start, end):
        dtstart = ev.get("DTSTART")
        if dtstart is None:
            continue
        s, all_day = localize(dtstart.dt, tz)
        e = None
        if ev.get("DTEND") is not None:
            e, _ = localize(ev.get("DTEND").dt, tz)
        title = _text(ev, "SUMMARY") or "(untitled)"
        status = str(ev.get("STATUS", "")).upper()
        out.append(
            RawEvent(
                series_id=series.id,
                start=s,
                end=e,
                all_day=all_day,
                title=title,
                abstract=truncate(_text(ev, "DESCRIPTION")),
                url=_text(ev, "URL"),
                location=_text(ev, "LOCATION"),
                source_uid=_text(ev, "UID"),
                cancelled=status == "CANCELLED" or title.lower().startswith("cancel"),
            )
        )
    return out
