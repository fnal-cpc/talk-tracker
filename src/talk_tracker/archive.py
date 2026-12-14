"""Event archive (PLAN.md §5.4): ``data/events/YYYY-MM.jsonl``, one event per line.

* Files are partitioned by the month of the event's start, in its institution's time zone,
  and sorted by (start, series, event id), so that diffs stay small and readable.
* :meth:`Archive.upsert` adds events it has not seen, refreshes ``last_seen`` on events it
  has, and replaces the content (setting ``last_changed``) when a listing was edited.
  ``first_seen`` never moves. Events that disappear from a source are kept: their
  ``last_seen`` simply stops advancing.
* ``first_seen``/``last_seen``/``last_changed`` are dates, so repeating a scrape on the same
  day leaves every file byte-for-byte unchanged (idempotent). Files are only rewritten when
  their content changes.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

from .models import Event, Institution, RawEvent, Series, make_event_id
from .parse import parse_speakers

DEFAULT_ROOT = Path("data/events")


def to_event(raw: RawEvent, series: Series, institution: Institution, seen: date) -> Event:
    """Archive record for one listing, as first seen on ``seen``."""
    tz = ZoneInfo(institution.timezone)
    fields = {
        "series_id": series.id,
        "institution_id": institution.id,
        "start": raw.start,
        "end": raw.end,
        "all_day": raw.all_day,
        "title": raw.title,
        "speaker_raw": raw.speaker_raw,
        "speakers": parse_speakers(raw, series),
        "abstract": raw.abstract,
        "url": raw.url or series.url,
        "location": raw.location,
        "label": raw.label,
        "adapter": series.adapter,
        "source_uid": raw.source_uid,
        "cancelled": raw.cancelled,
    }
    event_id = make_event_id(series.id, raw.start.astimezone(tz).date(), raw.title, raw.source_uid)
    probe = Event(event_id=event_id, first_seen=seen, last_seen=seen, content_hash="", **fields)
    content = probe.model_dump(mode="json", include=set(Event.CONTENT_FIELDS))
    return probe.model_copy(update={"content_hash": Event.compute_content_hash(content)})


@dataclass
class UpsertStats:
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    files_written: int = 0

    def __str__(self) -> str:
        return (
            f"archive: {self.new} new, {self.changed} changed, {self.unchanged} unchanged "
            f"({self.files_written} file(s) written)"
        )


def _sort_key(e: Event) -> tuple[str, str, str]:
    return (e.start.isoformat(), e.series_id, e.event_id)


class Archive:
    def __init__(self, root: str | Path = DEFAULT_ROOT, timezones: dict[str, str] | None = None):
        self.root = Path(root)
        #: institution id -> IANA zone, for month partitioning (defaults to the event's own
        #: offset when an institution is unknown)
        self.timezones = timezones or {}

    # ------------------------------------------------------------------ files

    def month_of(self, e: Event) -> str:
        tz = self.timezones.get(e.institution_id)
        start = e.start.astimezone(ZoneInfo(tz)) if tz else e.start
        return f"{start.year:04d}-{start.month:02d}"

    def path(self, month: str) -> Path:
        return self.root / f"{month}.jsonl"

    def months(self) -> list[str]:
        return sorted(p.stem for p in self.root.glob("????-??.jsonl"))

    def load_month(self, month: str) -> dict[str, Event]:
        path = self.path(month)
        if not path.exists():
            return {}
        out: dict[str, Event] = {}
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if line.strip():
                try:
                    e = Event.model_validate_json(line)
                except ValueError as exc:
                    raise ValueError(f"{path}:{n}: invalid event record: {exc}") from exc
                out[e.event_id] = e
        return out

    @staticmethod
    def render(events: Iterable[Event]) -> str:
        return "".join(
            json.dumps(e.model_dump(mode="json"), ensure_ascii=False) + "\n"
            for e in sorted(events, key=_sort_key)
        )

    def _write(self, month: str, events: dict[str, Event]) -> bool:
        text = self.render(events.values())
        path = self.path(month)
        if path.exists() and path.read_text(encoding="utf-8") == text:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".jsonl.tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
        return True

    # ------------------------------------------------------------------ queries

    def iter_events(self, start: date | None = None, end: date | None = None) -> Iterator[Event]:
        """Archived events with ``start <= event date < end`` (dates in local time)."""
        for month in self.months():
            first = date.fromisoformat(f"{month}-01")
            if end is not None and first >= end:
                continue
            if start is not None and (first.year, first.month) < (start.year, start.month):
                continue
            for e in sorted(self.load_month(month).values(), key=_sort_key):
                tz = self.timezones.get(e.institution_id)
                d = (e.start.astimezone(ZoneInfo(tz)) if tz else e.start).date()
                if (start is None or d >= start) and (end is None or d < end):
                    yield e

    # ------------------------------------------------------------------ updates

    def upsert(self, events: Iterable[Event]) -> UpsertStats:
        """Merge freshly scraped events (``first_seen == last_seen ==`` scrape date)."""
        stats = UpsertStats()
        by_month: dict[str, dict[str, Event]] = {}
        for e in events:  # the last listing of a duplicated event wins
            by_month.setdefault(self.month_of(e), {})[e.event_id] = e
        for month, incoming in sorted(by_month.items()):
            stored = self.load_month(month)
            for event_id, fresh in incoming.items():
                old = stored.get(event_id)
                if old is None:
                    stored[event_id] = fresh
                    stats.new += 1
                    continue
                seen = max(old.last_seen, fresh.last_seen)
                if old.content_hash == fresh.content_hash:
                    stored[event_id] = old.model_copy(update={"last_seen": seen})
                    stats.unchanged += 1
                else:
                    stored[event_id] = fresh.model_copy(
                        update={
                            "first_seen": old.first_seen,
                            "last_seen": seen,
                            "last_changed": fresh.last_seen,
                        }
                    )
                    stats.changed += 1
            stats.files_written += self._write(month, stored)
        return stats


__all__ = ["DEFAULT_ROOT", "Archive", "UpsertStats", "to_event"]
