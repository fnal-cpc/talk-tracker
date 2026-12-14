"""Run adapters over registry series (``talk-tracker scrape`` / ``capture``).

``scrape`` fetches, reports per series, and merges the events into the archive
(``data/events``, see ``archive.py``); it can also dump the raw events as JSON Lines.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .adapters import ADAPTERS, AdapterError, NotConfigured, get_adapter
from .archive import Archive, UpsertStats, to_event
from .models import RawEvent, Series
from .registry import Registry

DEFAULT_PAST_DAYS = 14
DEFAULT_FUTURE_DAYS = 180


@dataclass
class SeriesResult:
    series_id: str
    adapter: str
    status: str  # ok | error | not_configured | unsupported | inactive
    events: int = 0
    message: str = ""
    seconds: float = 0.0


@dataclass
class RunResult:
    started: str
    window: tuple[str, str]
    results: list[SeriesResult] = field(default_factory=list)
    requests: int = 0

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.results:
            out[r.status] = out.get(r.status, 0) + 1
        return out

    def to_dict(self) -> dict:
        d = asdict(self)
        d["counts"] = self.counts()
        return d


def default_window(today: date | None = None) -> tuple[date, date]:
    today = today or date.today()
    return today - timedelta(days=DEFAULT_PAST_DAYS), today + timedelta(days=DEFAULT_FUTURE_DAYS)


def run(
    registry: Registry,
    fetcher_for,  # callable(series) -> fetcher
    start: date,
    end: date,
    series_ids: set[str] | None = None,
    include_inactive: bool = False,
) -> tuple[RunResult, list[RawEvent]]:
    """Fetch each selected series over ``[start, end)`` (dates in each institution's zone)."""
    rr = RunResult(
        started=datetime.now(UTC).isoformat(timespec="seconds"),
        window=(start.isoformat(), end.isoformat()),
    )
    events: list[RawEvent] = []
    for inst, s in registry.iter_series():
        if series_ids is not None and s.id not in series_ids:
            continue
        res = SeriesResult(s.id, str(s.adapter), "ok")
        rr.results.append(res)
        if not s.active and not include_inactive and series_ids is None:
            res.status, res.message = "inactive", "active: false"
            continue
        if str(s.adapter) == "unsupported":
            res.status, res.message = "unsupported", s.notes.splitlines()[-1] if s.notes else ""
            continue
        if str(s.adapter) not in ADAPTERS:
            res.status, res.message = "not_configured", f"adapter {s.adapter} not implemented"
            continue
        tz = ZoneInfo(inst.timezone)
        t0 = time.monotonic()
        fetcher = fetcher_for(s)
        try:
            evs = get_adapter(str(s.adapter), fetcher).fetch(
                s,
                datetime.combine(start, datetime.min.time(), tzinfo=tz),
                datetime.combine(end, datetime.min.time(), tzinfo=tz),
                tz,
            )
        except NotConfigured as exc:
            res.status, res.message = "not_configured", str(exc).split(": ", 1)[-1]
        except AdapterError as exc:
            res.status, res.message = "error", str(exc).split(": ", 1)[-1]
        else:
            res.events = len(evs)
            events.extend(evs)
        res.seconds = round(time.monotonic() - t0, 2)
        rr.requests += getattr(fetcher, "requests", 0)
    return rr, events


def archive_events(
    registry: Registry, events: list[RawEvent], root: Path, seen: date | None = None
) -> UpsertStats:
    """Merge raw events into the archive under ``root`` as seen on ``seen`` (default today)."""
    seen = seen or date.today()
    archive = Archive(root, {inst.id: inst.timezone for inst in registry.institutions})
    records = []
    for raw in events:
        inst, series = registry.series_by_id(raw.series_id)
        records.append(to_event(raw, series, inst, seen))
    return archive.upsert(records)


def render_summary(rr: RunResult) -> str:
    lines = [
        f"window {rr.window[0]} .. {rr.window[1]} (end exclusive); "
        + ", ".join(f"{k}: {v}" for k, v in sorted(rr.counts().items())),
        "",
        "| series | adapter | status | events | message |",
        "|---|---|---|---|---|",
    ]
    for r in rr.results:
        msg = r.message.replace("|", "\\|")
        lines.append(f"| {r.series_id} | {r.adapter} | {r.status} | {r.events} | {msg} |")
    return "\n".join(lines) + "\n"


def write_events_jsonl(events: list[RawEvent], path: Path | None) -> str:
    text = "".join(json.dumps(e.model_dump(mode="json"), ensure_ascii=False) + "\n" for e in events)
    if path is not None:
        path.write_text(text, encoding="utf-8")
    return text


def write_run_log(rr: RunResult, log_dir: Path) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = rr.started.replace(":", "").replace("-", "")[:13]  # YYYYMMDDTHHMM
    path = log_dir / f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}T{stamp[9:13]}.json"
    path.write_text(json.dumps(rr.to_dict(), indent=1) + "\n", encoding="utf-8")
    return path


def series_window_file(store_dir: Path, start: date, end: date, n_events: int) -> None:
    (store_dir / "window.json").write_text(
        json.dumps({"from": start.isoformat(), "to": end.isoformat(), "events": n_events}) + "\n",
        encoding="utf-8",
    )


__all__ = [
    "RunResult",
    "Series",
    "archive_events",
    "SeriesResult",
    "default_window",
    "render_summary",
    "run",
    "series_window_file",
    "write_events_jsonl",
    "write_run_log",
]
