"""Indico HTTP export API, for seminar series kept in an Indico category.

params: ``base_url``, ``category`` (required); ``detail: contributions`` (optional).

``GET {base_url}/export/categ/{category}.json?from=YYYY-MM-DD&to=YYYY-MM-DD&order=start``.
Speakers of Indico "lecture" events are listed as ``chairs``. "Meeting" events (e.g. the
Fermilab Wine & Cheese) have no chairs: their speakers are on the contributions, which
the export includes with ``detail=contributions``. Names are given as "Given Surname"
(from ``first_name``/``last_name``; ``fullName`` is "Surname, Given").
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from dateutil import parser as dtparser

from ..models import RawEvent, Series
from .base import Adapter, clean_text, day_before, truncate


def _when(d: dict | None, tz: ZoneInfo) -> datetime | None:
    if not d or not d.get("date"):
        return None
    value = dtparser.isoparse(f"{d['date']}T{d.get('time') or '00:00:00'}")
    return value.replace(tzinfo=ZoneInfo(d["tz"]) if d.get("tz") else tz)


def _person(p: dict) -> str:
    given = " ".join(x for x in (p.get("first_name"), p.get("last_name")) if x)
    name = given or p.get("fullName") or ""
    aff = p.get("affiliation")
    return f"{name} ({aff})" if aff else name


def _speakers(r: dict) -> str | None:
    people = [c for c in r.get("chairs") or [] if isinstance(c, dict)]
    if not people:  # meetings: speakers of the contributions, in order, without repeats
        for c in r.get("contributions") or []:
            people += [s for s in (c.get("speakers") or []) if isinstance(s, dict)]
    names = list(dict.fromkeys(_person(p) for p in people if _person(p)))
    return "; ".join(names) or None


class IndicoAdapter(Adapter):
    name = "indico"
    required_params = ("base_url", "category")

    def fetch_raw(self, series: Series, start: datetime, end: datetime, tz: ZoneInfo):
        p = series.params
        url = f"{p['base_url'].rstrip('/')}/export/categ/{p['category']}.json"
        query = {"from": start.date().isoformat(), "to": day_before(end).isoformat()}
        query["order"] = "start"
        if p.get("detail"):
            query["detail"] = p["detail"]
        data = self.fetcher.get(url, query).json()
        if "results" not in data:
            raise self.error(series, "Indico response has no 'results'")
        out = []
        for r in data["results"]:
            s = _when(r.get("startDate"), tz)
            if s is None:
                continue
            out.append(
                RawEvent(
                    series_id=series.id,
                    start=s,
                    end=_when(r.get("endDate"), tz),
                    title=clean_text(r.get("title")) or "(untitled)",
                    speaker_raw=_speakers(r),
                    abstract=truncate(clean_text(r.get("description"))),
                    url=r.get("url"),
                    location=clean_text(r.get("roomFullname") or r.get("location")),
                    source_uid=str(r.get("id")) if r.get("id") is not None else None,
                    label=r.get("category"),
                    cancelled="cancel" in (r.get("title") or "").lower(),
                )
            )
        return out
