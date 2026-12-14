"""WordPress "The Events Calendar" REST API.

params: ``base_url`` (required); optional ``categories`` (slug or list of slugs).

``GET {base_url}/wp-json/tribe/events/v1/events?start_date=&end_date=&per_page=50&page=N``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from dateutil import parser as dtparser

from ..models import RawEvent, Series
from .base import Adapter, clean_text, truncate

MAX_PAGES = 50


def _dt(ev: dict, key: str, tz: ZoneInfo) -> datetime | None:
    utc = ev.get(f"utc_{key}")
    if utc:
        return dtparser.parse(utc).replace(tzinfo=UTC).astimezone(tz)
    local = ev.get(key)
    if not local:
        return None
    zone = ZoneInfo(ev["timezone"]) if ev.get("timezone", "").count("/") else tz
    return dtparser.parse(local).replace(tzinfo=zone)


class TribeAdapter(Adapter):
    name = "tribe"
    required_params = ("base_url",)

    def fetch_raw(self, series: Series, start: datetime, end: datetime, tz: ZoneInfo):
        p = series.params
        url = f"{p['base_url'].rstrip('/')}/wp-json/tribe/events/v1/events"
        cats = p.get("categories")
        query = {
            "start_date": start.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S"),
            "end_date": end.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S"),
            "per_page": 50,
            "categories": ",".join(cats) if isinstance(cats, list) else cats,
        }
        out: list[RawEvent] = []
        for page in range(1, MAX_PAGES + 1):
            resp = self.fetcher.request(url, {**query, "page": page})
            if resp.status == 404:
                body = resp.json() if resp.body.lstrip().startswith(b"{") else {}
                if (
                    "no_events" in str(body.get("code", ""))
                    or "not found" in str(body.get("message", "")).lower()
                ):
                    break  # the API answers 404 when the window has no events
                raise self.error(series, f"HTTP 404 from {resp.url}")
            if resp.status >= 400:
                raise self.error(series, f"HTTP {resp.status} from {resp.url}")
            data = resp.json()
            for ev in data.get("events", []):
                s = _dt(ev, "start_date", tz)
                if s is None:
                    continue
                cats_ = ", ".join(c.get("name", "") for c in ev.get("categories") or []) or None
                out.append(
                    RawEvent(
                        series_id=series.id,
                        start=s,
                        end=_dt(ev, "end_date", tz),
                        all_day=bool(ev.get("all_day")),
                        title=clean_text(ev.get("title")) or "(untitled)",
                        abstract=truncate(clean_text(ev.get("description"))),
                        url=ev.get("url"),
                        location=clean_text((ev.get("venue") or {}).get("venue"))
                        if isinstance(ev.get("venue"), dict)
                        else None,
                        source_uid=str(ev.get("id")),
                        label=cats_,
                        cancelled=str(ev.get("status", "")).lower() == "cancelled",
                    )
                )
            if page >= int(data.get("total_pages") or 1):
                break
        else:
            raise self.error(series, f"more than {MAX_PAGES} pages")
        return out
