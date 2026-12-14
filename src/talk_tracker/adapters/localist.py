"""Localist calendars (e.g. events.stanford.edu).

params: ``base_url`` (required); optional ``type`` (filter id or list of ids),
``group_id``, ``keyword``, and ``department`` - a department slug as in the human URL
``/department/<slug>``; optional ``department_id`` (sent as ``group_id``). Without
``department_id`` a department slug is resolved to its filter id through
``/api/2/events/filters`` so the server filters; if that fails, all events in the window
are fetched and filtered client-side.

``GET {base_url}/api/2/events?start=YYYY-MM-DD&end=YYYY-MM-DD&pp=100&page=N``.
"""

from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from dateutil import parser as dtparser

from ..models import RawEvent, Series
from .base import Adapter, clean_text, day_before, truncate

MAX_PAGES = 50


def slug(name: str) -> str:
    """Localist-style slug: ``"Applied Physics/Physics Colloquium"`` ->
    ``"applied_physicsphysics_colloquium"``."""
    return re.sub(r"[^a-z0-9_]", "", name.lower().replace(" ", "_"))


def _departments(ev: dict) -> list[str]:
    names = [d.get("name", "") for d in ev.get("departments") or []]
    filters = ev.get("filters") or {}
    names += [d.get("name", "") for d in filters.get("departments") or []]
    return [n for n in names if n]


class LocalistAdapter(Adapter):
    name = "localist"
    required_params = ("base_url",)

    def fetch_raw(self, series: Series, start: datetime, end: datetime, tz: ZoneInfo):
        p = series.params
        url = f"{p['base_url'].rstrip('/')}/api/2/events"
        query = {
            "start": start.date().isoformat(),
            "end": day_before(end).isoformat(),
            "pp": 100,
            "type": p.get("type"),
            # department ids are passed as group_id; the department filter below is
            # still applied, so results stay correct if the server ignores it
            "group_id": p.get("group_id") or p.get("department_id"),
            "keyword": p.get("keyword"),
        }
        dept = p.get("department")
        if dept and not p.get("type") and not p.get("department_id"):
            type_id = self._resolve_department(p["base_url"], dept)
            if type_id is not None:
                query["type"] = type_id
        out: list[RawEvent] = []
        for page in range(1, MAX_PAGES + 1):
            data = self.fetcher.get(url, {**query, "page": page}).json()
            for wrapper in data.get("events", []):
                ev = wrapper.get("event", wrapper)
                if dept and dept not in {slug(n) for n in _departments(ev)}:
                    continue
                out.extend(self._instances(series, ev, tz))
            info = data.get("page") or {}
            if not info or info.get("current", page) >= info.get("total", page):
                break
        else:
            raise self.error(series, f"more than {MAX_PAGES} pages; narrow the query")
        return out

    def _resolve_department(self, base_url: str, dept: str) -> int | None:
        try:
            data = self.fetcher.get(f"{base_url.rstrip('/')}/api/2/events/filters").json()
        except Exception:  # noqa: BLE001 - resolution is an optimisation only
            return None
        for item in data.get("departments", []) if isinstance(data, dict) else []:
            if isinstance(item, dict) and slug(item.get("name", "")) == dept:
                return item.get("id")
        return None

    def _instances(self, series: Series, ev: dict, tz: ZoneInfo) -> list[RawEvent]:
        out = []
        for inst in ev.get("event_instances") or []:
            i = inst.get("event_instance", inst)
            if not i.get("start"):
                continue
            s = dtparser.isoparse(i["start"])
            if s.tzinfo is None:
                s = s.replace(tzinfo=tz)
            e = dtparser.isoparse(i["end"]) if i.get("end") else None
            if e is not None and e.tzinfo is None:
                e = e.replace(tzinfo=tz)
            out.append(
                RawEvent(
                    series_id=series.id,
                    start=s,
                    end=e,
                    all_day=bool(i.get("all_day")),
                    title=clean_text(ev.get("title")) or "(untitled)",
                    abstract=truncate(
                        clean_text(ev.get("description_text") or ev.get("description"))
                    ),
                    url=ev.get("localist_url") or ev.get("url"),
                    location=clean_text(ev.get("location_name") or ev.get("location")),
                    source_uid=f"{ev.get('id')}:{i.get('id', s.isoformat())}",
                    label=", ".join(_departments(ev)) or None,
                    cancelled=str(ev.get("status", "")).lower() == "cancelled",
                )
            )
        return out
