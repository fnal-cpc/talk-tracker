"""Replay live-captured fixtures (tests/fixtures/live/<series_id>/) through the adapters."""

from __future__ import annotations

import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from talk_tracker.adapters import get_adapter
from talk_tracker.fetch import ReplayFetcher
from talk_tracker.registry import load_registry

from .conftest import FIXTURES, REPO

LIVE = FIXTURES / "live"
CAPTURED = sorted(p.parent for p in LIVE.glob("*/window.json"))


@pytest.mark.skipif(not CAPTURED, reason="no live fixtures captured yet")
@pytest.mark.parametrize("store", CAPTURED, ids=lambda p: p.name)
def test_replay(store):
    reg = load_registry(REPO / "registry")
    inst, series = reg.series_by_id(store.name)
    window = json.loads((store / "window.json").read_text())
    tz = ZoneInfo(inst.timezone)
    start = datetime.combine(date.fromisoformat(window["from"]), datetime.min.time(), tzinfo=tz)
    end = datetime.combine(date.fromisoformat(window["to"]), datetime.min.time(), tzinfo=tz)
    events = get_adapter(str(series.adapter), ReplayFetcher(store)).fetch(series, start, end, tz)
    assert len(events) == window["events"]
    for e in events:
        assert start <= e.start < end and e.title
    if str(series.adapter) != "html":
        return  # feed queries depend on the window, so only the captured window replays
    # pages that list only upcoming talks may have none in the capture window: the parser
    # must still find entries over a wide window
    wide = get_adapter(str(series.adapter), ReplayFetcher(store)).fetch(
        series, start.replace(year=start.year - 1), end.replace(year=end.year + 1), tz
    )
    assert len(wide) >= max(1, len(events))
