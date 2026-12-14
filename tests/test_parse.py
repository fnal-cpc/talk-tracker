"""Speaker parsing (PLAN.md §5.3). Shapes are taken from the live listings; names are fictional."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from talk_tracker.models import RawEvent, Series, Speaker
from talk_tracker.parse import looks_like_name, parse_speakers, speakers_from_title, split_speakers

NY = ZoneInfo("America/New_York")


def S(name, aff=None):
    return Speaker(name=name, affiliation=aff)


@pytest.mark.parametrize(
    "text",
    [
        "Jane Example",
        "Jane Q. Example",
        "C. Robin Testcase",
        "Rosa Núñez-Ríos",
        "Kim O'Mock",
        "Lin Du",
        "Lee A. Dummy",
        "Kim I. Mock",
        "Ana de la Fixture",
        "Maria van der Sample",
        "Júlia Sample I Fixture",
    ],
)
def test_names(text):
    assert looks_like_name(text)


@pytest.mark.parametrize(
    "text",
    [
        "Dark Matter",
        "Example University",
        "Institute of Example Physics",
        "NASA Goddard",
        "TBA Session",
        "Monday Colloquium",
        "Thanksgiving Week",
        "The Dark Universe",
        "Jane",
        "Jane Q.",
        "Results from CMS",
        "1 minute intro slides",
        "A New Look at Example",
    ],
)
def test_not_names(text):
    assert not looks_like_name(text)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Jane Example (Example U)", [S("Jane Example", "Example U")]),
        ("Jane Example, Example Lab", [S("Jane Example", "Example Lab")]),
        (
            "Jane Example, Example Lab and University of Example",
            [S("Jane Example", "Example Lab and University of Example")],
        ),
        ("Jane Example (Example U (US))", [S("Jane Example", "Example U (US)")]),
        (
            "Prof. Jane Example, Example Institute (VIRTUAL)",
            [S("Jane Example", "Example Institute")],
        ),
        ("TBA Jane Example, Example U", [S("Jane Example", "Example U")]),
        ("Jane Example; Tom Placeholder (Lab)", [S("Jane Example"), S("Tom Placeholder", "Lab")]),
        (
            "Jane Example (U A) / Tom Placeholder (Lab B)",
            [S("Jane Example", "U A"), S("Tom Placeholder", "Lab B")],
        ),
        ("Jane Example and Tom Placeholder", [S("Jane Example"), S("Tom Placeholder")]),
        ("Jane Example & Tom Placeholder", [S("Jane Example"), S("Tom Placeholder")]),
        (
            "Pat Stub (Lab) / Lee Dummy, Kim Mock, and Lin Du (Lab)",
            [S("Pat Stub", "Lab"), S("Lee Dummy"), S("Kim Mock"), S("Lin Du", "Lab")],
        ),
        ("1 minute intro slides", []),
        ("", []),
        (None, []),
    ],
)
def test_split_speakers(raw, expected):
    assert split_speakers(raw) == expected


@pytest.mark.parametrize(
    "title, expected",
    [
        ("Jane Example: Dark matter in dwarf galaxies", [S("Jane Example")]),
        ("Physics Colloquium with Jane Example: Who ordered that?", [S("Jane Example")]),
        (
            "Speaker: Jane Example (Example Lab) – Title: First measurement of things",
            [S("Jane Example", "Example Lab")],
        ),
        (
            "Speakers: Jane Example and Tom Placeholder (Lab) – Title: Plasma",
            [S("Jane Example"), S("Tom Placeholder", "Lab")],
        ),
        ('Colloquium: Jane Example: "Don\'t Be Dense: Supernovae"', [S("Jane Example")]),
        (
            'Applied Physics/Physics Colloquium: Jane Example - " The Search for Axions"',
            [S("Jane Example")],
        ),
        (
            "Applied Physics/Physics Colloquium: Jane Example & Tom Placeholder (State of Things)",
            [S("Jane Example"), S("Tom Placeholder", "State of Things")],
        ),
        (
            "Monday Colloquium: Prof. Jane Example, Example University",
            [S("Jane Example", "Example University")],
        ),
        ("Soft Matter Seminar - Jane Example (Example U)", [S("Jane Example", "Example U")]),
        ("Soft Matter Seminar—Jane Example (Example U)", [S("Jane Example", "Example U")]),
        ("Talk by Jane Example", [S("Jane Example")]),
        # not speakers
        ("CfA Colloquium: The Large-Scale Structure of Baryons", []),
        ("Dark Matter: A Review", []),
        ("No Colloquium - Thanksgiving Week", []),
        ("Astronomy Lightning Talks", []),
        ("--- rescheduled ---", []),
    ],
)
def test_speakers_from_title(title, expected):
    assert speakers_from_title(title) == expected


def _raw(title, speaker_raw=None):
    return RawEvent(
        series_id="x-s",
        start=datetime(2026, 9, 1, 16, tzinfo=NY),
        title=title,
        speaker_raw=speaker_raw,
    )


def _series(**params):
    return Series(
        id="x-s",
        name="S",
        type="seminar",
        url="https://www.example.org/",
        adapter="html",
        params=params,
        domains=["www.example.org"],
    )


def test_speaker_field_preferred_over_title():
    assert parse_speakers(_raw("Tom Placeholder: Talk", "Jane Example (U)")) == [
        S("Jane Example", "U")
    ]


def test_title_used_when_speaker_field_names_nobody():
    assert parse_speakers(_raw("Jane Example: Talk", "Special event")) == [S("Jane Example")]


def test_series_speaker_pattern():
    series = _series(speaker_pattern=r"\[(?P<speaker>[^\]|]+)\|(?P<affiliation>[^\]]+)\]")
    assert parse_speakers(_raw("Talk title [Jane Example|Example U]"), series) == [
        S("Jane Example", "Example U")
    ]
    assert parse_speakers(_raw("Jane Example: Talk"), series) == [S("Jane Example")]  # fallback
