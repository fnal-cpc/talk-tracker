"""Event archive (PLAN.md §5.4) and the M3 exit criterion: re-running scrape is idempotent."""

from __future__ import annotations

import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from talk_tracker.archive import Archive, to_event
from talk_tracker.fetch import ReplayFetcher
from talk_tracker.models import Institution, RawEvent, Series, Speaker
from talk_tracker.registry import load_registry
from talk_tracker.scrape import archive_events, run

from .conftest import FIXTURES, REPO

CHI = ZoneInfo("America/Chicago")
D1, D2, D3 = date(2026, 12, 1), date(2026, 12, 8), date(2026, 12, 15)

SERIES = Series(
    id="x-colloq",
    name="Colloquium",
    type="colloquium",
    url="https://www.example.org/colloquium",
    adapter="ical",
    params={"ics_url": "https://www.example.org/c.ics"},
    domains=["www.example.org"],
)
INST = Institution(id="x", name="X", country="US", timezone="America/Chicago", series=[SERIES])


def raw(title="Jane Example: Dark matter", start=datetime(2026, 9, 14, 16, tzinfo=CHI), **kw):
    return RawEvent(series_id="x-colloq", start=start, title=title, **kw)


def archive(tmp_path):
    return Archive(tmp_path / "events", {"x": "America/Chicago"})


def test_to_event_fields():
    e = to_event(raw(abstract="A", source_uid="u1"), SERIES, INST, D1)
    assert e.institution_id == "x" and e.adapter == "ical"
    assert e.url == SERIES.url  # no event URL: series page
    assert e.speakers == [Speaker(name="Jane Example")]
    assert e.first_seen == e.last_seen == D1 and e.last_changed is None
    assert len(e.content_hash) == 40


def test_event_id_prefers_source_uid():
    a = to_event(raw("TBA", source_uid="u1"), SERIES, INST, D1)
    b = to_event(raw("Jane Example: Real title", source_uid="u1"), SERIES, INST, D1)
    assert a.event_id == b.event_id  # title edit keeps the id
    c = to_event(raw("TBA"), SERIES, INST, D1)
    d = to_event(raw("Jane Example: Real title"), SERIES, INST, D1)
    assert c.event_id != d.event_id  # no uid: the title is part of the id
    later = raw("TBA", start=datetime(2026, 9, 21, 16, tzinfo=CHI), source_uid="u1")
    assert to_event(later, SERIES, INST, D1).event_id != a.event_id  # recurring: date counts


def test_upsert_new_then_same_day_rerun_is_byte_identical(tmp_path):
    arc = archive(tmp_path)
    evs = [to_event(raw(), SERIES, INST, D1), to_event(raw("Tom Placeholder: X"), SERIES, INST, D1)]
    s1 = arc.upsert(evs)
    assert (s1.new, s1.changed, s1.unchanged, s1.files_written) == (2, 0, 0, 1)
    path = arc.path("2026-09")
    before = path.read_bytes()
    mtime = path.stat().st_mtime_ns
    s2 = arc.upsert(
        [to_event(raw(), SERIES, INST, D1), to_event(raw("Tom Placeholder: X"), SERIES, INST, D1)]
    )
    assert (s2.new, s2.changed, s2.unchanged, s2.files_written) == (0, 0, 2, 0)
    assert path.read_bytes() == before and path.stat().st_mtime_ns == mtime


def test_later_scrape_advances_last_seen_only(tmp_path):
    arc = archive(tmp_path)
    arc.upsert([to_event(raw(), SERIES, INST, D1)])
    stats = arc.upsert([to_event(raw(), SERIES, INST, D2)])
    assert stats.unchanged == 1 and stats.files_written == 1
    (e,) = arc.load_month("2026-09").values()
    assert (e.first_seen, e.last_seen, e.last_changed) == (D1, D2, None)


def test_edit_replaces_content_and_keeps_first_seen(tmp_path):
    arc = archive(tmp_path)
    arc.upsert([to_event(raw("TBA", source_uid="u1"), SERIES, INST, D1)])
    edited = raw("Jane Example: Real title", source_uid="u1", cancelled=True)
    stats = arc.upsert([to_event(edited, SERIES, INST, D2)])
    assert stats.changed == 1
    (e,) = arc.load_month("2026-09").values()
    assert e.title == "Jane Example: Real title" and e.cancelled
    assert e.speakers == [Speaker(name="Jane Example")]
    assert (e.first_seen, e.last_seen, e.last_changed) == (D1, D2, D2)


def test_disappeared_events_are_kept(tmp_path):
    arc = archive(tmp_path)
    arc.upsert(
        [to_event(raw(), SERIES, INST, D1), to_event(raw("Tom Placeholder: X"), SERIES, INST, D1)]
    )
    arc.upsert([to_event(raw(), SERIES, INST, D3)])
    seen = {e.title: e.last_seen for e in arc.load_month("2026-09").values()}
    assert seen == {"Jane Example: Dark matter": D3, "Tom Placeholder: X": D1}


def test_partition_by_local_month_and_sorted(tmp_path):
    arc = archive(tmp_path)
    late = raw("Late", start=datetime(2026, 9, 30, 23, 30, tzinfo=CHI))  # Oct 1 in UTC
    early = raw("Early", start=datetime(2026, 9, 2, 9, tzinfo=CHI))
    october = raw("Oct", start=datetime(2026, 10, 1, 9, tzinfo=CHI))
    arc.upsert([to_event(e, SERIES, INST, D1) for e in (late, october, early)])
    assert arc.months() == ["2026-09", "2026-10"]
    lines = arc.path("2026-09").read_text().splitlines()
    assert [json.loads(x)["title"] for x in lines] == ["Early", "Late"]
    assert [e.title for e in arc.iter_events(date(2026, 9, 30), date(2026, 10, 2))] == [
        "Late",
        "Oct",
    ]


def test_duplicate_listing_in_one_batch_counts_once(tmp_path):
    arc = archive(tmp_path)
    stats = arc.upsert([to_event(raw(), SERIES, INST, D1), to_event(raw(), SERIES, INST, D1)])
    assert stats.new == 1 and len(arc.load_month("2026-09")) == 1


def test_invalid_line_reports_location(tmp_path):
    arc = archive(tmp_path)
    arc.root.mkdir(parents=True)
    arc.path("2026-09").write_text('{"event_id": "x"}\n')
    with pytest.raises(ValueError, match=r"2026-09\.jsonl:1: invalid event record"):
        arc.load_month("2026-09")


# --------------------------------------------------------------------------- exit criterion


def _replay_all(reg):
    """Every live fixture through scrape.run, as one scrape over the capture window."""
    stores = {p.parent.name: p.parent for p in (FIXTURES / "live").glob("*/window.json")}
    events = []
    for sid, store in sorted(stores.items()):
        w = json.loads((store / "window.json").read_text())
        rr, evs = run(
            reg,
            lambda s, store=store: ReplayFetcher(store),
            date.fromisoformat(w["from"]),
            date.fromisoformat(w["to"]),
            {sid},
        )
        assert rr.counts() == {"ok": 1}, (sid, rr.results)
        events += evs
    return events


def test_rescrape_is_idempotent(tmp_path):
    reg = load_registry(REPO / "registry")
    events = _replay_all(reg)
    root = tmp_path / "events"
    first = archive_events(reg, events, root, seen=D1)
    assert first.new > 150 and first.changed == 0
    snapshot = {p.name: p.read_bytes() for p in root.glob("*.jsonl")}

    again = archive_events(reg, _replay_all(reg), root, seen=D1)
    assert (again.new, again.changed, again.files_written) == (0, 0, 0)
    assert again.unchanged == first.new
    assert {p.name: p.read_bytes() for p in root.glob("*.jsonl")} == snapshot

    later = archive_events(reg, _replay_all(reg), root, seen=D2)
    assert (later.new, later.changed) == (0, 0)
    total = sum(len(Archive(root).load_month(m)) for m in Archive(root).months())
    assert total == first.new  # no duplicates
