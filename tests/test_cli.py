from __future__ import annotations

import pytest

from talk_tracker.cli import main

from .conftest import FIXTURES, REPO


def test_validate_repo_registry(capsys):
    assert main(["--registry", str(REPO / "registry"), "validate"]) == 0
    assert "registry OK" in capsys.readouterr().out


def test_validate_with_roster(make_registry, capsys):
    root = make_registry(from_fixture="valid")
    rc = main(
        [
            "--registry",
            str(root),
            "validate",
            "--roster",
            str(FIXTURES / "people" / "fictional_group.txt"),
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "registry OK: 2 institution(s), 4 series (3 active), 4 domain(s)" in out
    assert "roster OK: 8 people (3 member, 1 joint, 1 postdoc, 2 student, 1 former)" in out
    assert "Placeholder" not in out  # names are not echoed


def test_validate_bad_roster(make_registry, tmp_path, capsys):
    bad = tmp_path / "group.txt"
    bad.write_text("Current Group Members:\n* Jane Example (0000-0002-1825-0098)\n")
    rc = main(["--registry", str(make_registry()), "validate", "--roster", str(bad)])
    assert rc == 1
    assert "roster INVALID" in capsys.readouterr().err


def test_validate_bad_registry(make_registry, capsys):
    root = make_registry({"x.yaml": "id: x\n"})
    assert main(["--registry", str(root), "validate"]) == 1
    assert "registry INVALID" in capsys.readouterr().err


def test_domains(make_registry, capsys):
    root = make_registry(from_fixture="valid")
    assert main(["--registry", str(root), "domains", "--active-only"]) == 0
    assert capsys.readouterr().out.split() == [
        "calendar.example.org",
        "events.example.org",
        "indico.example.com",
    ]


def test_registry_env_var(make_registry, monkeypatch, capsys):
    monkeypatch.setenv("TALK_TRACKER_REGISTRY", str(make_registry(from_fixture="valid")))
    assert main(["domains"]) == 0
    assert "astro.example.org" in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [
        ["report", "--month", "2026-09", "--roster", "r.txt"],
        ["check"],
        ["backfill", "--from", "2025-10-01"],
        ["evaluate", "--roster", "r.txt", "--known", "k.txt"],
    ],
)
def test_pending_commands(argv, capsys):
    assert main(argv) == 2
    assert "not implemented yet" in capsys.readouterr().err


def test_probe_unverified_selection(make_registry, monkeypatch, capsys):
    import talk_tracker.probe as probe

    seen = []

    def fake_probe(series, fetcher, check_feeds=True):
        seen.append(series.id)
        return probe.ProbeResult(series.id, series.url, str(series.adapter), error="skipped")

    monkeypatch.setattr(probe, "probe_series", fake_probe)
    text = (FIXTURES / "registry" / "valid" / "institutions" / "example-lab.yaml").read_text()
    root = make_registry(
        {
            "example-lab.yaml": text.replace(
                "    domains: [indico.example.com]",
                "    domains: [indico.example.com]\n    verified: true",
            )
        },
        from_fixture=None,
    )
    assert main(["--registry", str(root), "probe", "--unverified"]) == 0
    assert seen == []
    assert main(["--registry", str(root), "probe"]) == 0
    assert seen == ["example-lab-seminar"]
    assert "page: skipped" in capsys.readouterr().out


ICS = (
    b"BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:1\nDTSTART:20260915T200000Z\n"
    b"SUMMARY:Jane Example: Talk\nEND:VEVENT\nEND:VCALENDAR\n"
)

REG = """id: demo
name: Demo
country: US
timezone: America/Chicago
series:
  - id: demo-ical
    name: Colloquium
    type: colloquium
    url: https://www.example.org/c
    adapter: ical
    params: {ics_url: "https://cal.example.org/c.ics"}
    domains: [cal.example.org]
  - id: demo-html
    name: Seminar
    type: seminar
    url: https://www.example.org/s
    adapter: html
    params: {list_url: "https://www.example.org/s"}
    domains: [www.example.org]
  - id: demo-broken
    name: Broken
    type: seminar
    url: https://www.example.org/b
    adapter: ical
    params: {ics_url: "https://cal.example.org/b.ics"}
    domains: [cal.example.org]
  - id: demo-gone
    name: Gone
    type: other
    url: https://www.example.org/g
    adapter: unsupported
    domains: [www.example.org]
    notes: "Page refuses automated clients."
"""


class _FakeFetcher:
    def __init__(self, allowed_domains=None, delay=0, cache_dir=None, record_dir=None, **kw):
        from talk_tracker.fetch import Response, Store

        self.requests = 0
        self.record = Store(record_dir) if record_dir else None
        self._Response = Response

    def _resp(self, url, params=None):
        from talk_tracker.fetch import FetchError, build_url

        url = build_url(url, params)
        self.requests += 1
        if url == "https://www.example.org/s":
            r = self._Response(url, 200, b"<html>list</html>", "text/html")
            if self.record:
                self.record.put(r)
            return r
        if url == "https://cal.example.org/c.ics":
            r = self._Response(url, 200, ICS, "text/calendar")
            if self.record:
                self.record.put(r)
            return r
        raise FetchError(url, "HTTP 500", 500)

    get = request = _resp


def test_scrape_and_capture(make_registry, monkeypatch, tmp_path, capsys):
    import json

    import talk_tracker.fetch as fetch

    monkeypatch.setattr(fetch, "Fetcher", _FakeFetcher)
    root = make_registry({"demo.yaml": REG})
    events = tmp_path / "ev.jsonl"
    rc = main(
        [
            "--registry",
            str(root),
            "scrape",
            "--from",
            "2026-09-01",
            "--to",
            "2026-10-01",
            "--events",
            str(events),
            "--log-dir",
            str(tmp_path / "runs"),
            "--archive-dir",
            str(tmp_path / "events"),
        ]
    )
    out = capsys.readouterr()
    assert rc == 1  # one series errored
    assert "archive: 1 new, 0 changed, 0 unchanged (1 file(s) written)" in out.err
    (month,) = (tmp_path / "events").glob("*.jsonl")
    assert month.name == "2026-09.jsonl"
    assert "| demo-ical | ical | ok | 1 |" in out.out
    assert "| demo-html | html | not_configured | 0 |" in out.out
    assert "| demo-broken | ical | error | 0 | HTTP 500" in out.out
    assert "| demo-gone | unsupported | unsupported | 0 | Page refuses" in out.out
    (line,) = events.read_text().splitlines()
    assert json.loads(line)["title"] == "Jane Example: Talk"
    (log,) = (tmp_path / "runs").glob("*.json")
    assert json.loads(log.read_text())["counts"] == {
        "ok": 1,
        "not_configured": 1,
        "error": 1,
        "unsupported": 1,
    }

    # capture -> replay
    out_dir = tmp_path / "live"
    rc = main(
        [
            "--registry",
            str(root),
            "capture",
            "--series",
            "demo-ical",
            "--from",
            "2026-09-01",
            "--to",
            "2026-10-01",
            "--out",
            str(out_dir),
        ]
    )
    assert rc == 0
    assert json.loads((out_dir / "demo-ical" / "window.json").read_text())["events"] == 1
    # html series without selectors: the listing page is saved instead
    rc = main(["--registry", str(root), "capture", "--series", "demo-html", "--out", str(out_dir)])
    assert "| demo-html | html | page_saved | 0 |" in capsys.readouterr().out
    assert not (out_dir / "demo-html" / "window.json").exists()
    from talk_tracker.fetch import ReplayFetcher

    rf = ReplayFetcher(out_dir / "demo-ical")
    assert rf.get("https://cal.example.org/c.ics").body == ICS


def test_scrape_bad_arguments(make_registry, capsys):
    root = make_registry({"demo.yaml": REG})
    assert main(["--registry", str(root), "scrape", "--series", "nope"]) == 1
    assert (
        main(["--registry", str(root), "scrape", "--from", "2026-10-01", "--to", "2026-09-01"]) == 1
    )


def test_match_command(tmp_path, capsys):
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    from talk_tracker.archive import Archive, to_event
    from talk_tracker.models import RawEvent
    from talk_tracker.registry import load_registry

    reg = load_registry(REPO / "registry")
    inst, series = reg.series_by_id("fnal-colloquium")
    raw = RawEvent(
        series_id=series.id,
        start=datetime(2026, 9, 16, 16, tzinfo=ZoneInfo("America/Chicago")),
        title="Dark matter",
        speaker_raw="Jane Example (Fermilab)",
    )
    Archive(tmp_path, {inst.id: inst.timezone}).upsert(
        [to_event(raw, series, inst, date(2026, 12, 1))]
    )
    roster = str(FIXTURES / "people" / "fictional_group.txt")
    args = ["match", "--roster", roster, "--archive-dir", str(tmp_path), "--from", "2026-09-01"]
    assert main(args) == 0
    out = capsys.readouterr()
    assert (
        "| 2026-09-16 | Fermilab Colloquium | Jane Q. Example | member | high | speakers |"
        in out.out
    )
    assert "1 archived event(s) searched; matches: 1 high, 0 medium, 0 low" in out.err
    assert main(["match", "--roster", str(tmp_path / "missing.txt")]) == 1
