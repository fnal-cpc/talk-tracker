"""Northwestern PlanIt Purple XML feed.

params: ``base_url``, ``cal`` (required).

``GET {base_url}/xmlfeed?cal=<id>&days=0&start=mm-dd-yyyy&end=mm-dd-yyyy`` (documented at
northwestern.edu/web-resources/developer-resources/planitpurple-feeds/xml-feeds.html).
Each ``<event>`` has ``title``, ``isodate`` (or ``date`` + ``time``), ``ppurl``,
``description``, ``location``, ``cancelled``, ...
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime
from zoneinfo import ZoneInfo

from dateutil import parser as dtparser

from ..models import RawEvent, Series
from .base import Adapter, clean_text, day_before, truncate


def _child(el: ET.Element, name: str) -> str | None:
    for c in el:
        if c.tag.split("}")[-1].lower() == name:
            return (c.text or "").strip() or None
    return None


class PlanItPurpleAdapter(Adapter):
    name = "planitpurple"
    required_params = ("base_url", "cal")

    def fetch_raw(self, series: Series, start: datetime, end: datetime, tz: ZoneInfo):
        p = series.params
        resp = self.fetcher.get(
            f"{p['base_url'].rstrip('/')}/xmlfeed",
            {
                "cal": p["cal"],
                "days": 0,
                "start": start.astimezone(tz).strftime("%m-%d-%Y"),
                "end": day_before(end.astimezone(tz)).strftime("%m-%d-%Y"),
            },
        )
        root = ET.fromstring(resp.body)
        out = []
        for el in root.iter():
            if el.tag.split("}")[-1].lower() != "event":
                continue
            iso = _child(el, "isodate")
            if iso:
                s = dtparser.parse(iso)
            else:
                d, t = _child(el, "date"), _child(el, "time")
                if not d:
                    continue
                s = dtparser.parse(f"{d} {(t or '').split('-')[0]}".strip())
            if s.tzinfo is None:
                s = s.replace(tzinfo=tz)
            out.append(
                RawEvent(
                    series_id=series.id,
                    start=s,
                    title=clean_text(_child(el, "title")) or "(untitled)",
                    abstract=truncate(
                        clean_text(_child(el, "description_html") or _child(el, "description"))
                    ),
                    url=_child(el, "ppurl") or _child(el, "externalurl"),
                    location=clean_text(_child(el, "location")),
                    source_uid=_child(el, "id") or el.get("id"),
                    cancelled=(_child(el, "cancelled") or "").lower() in ("1", "true", "yes"),
                )
            )
        return out
