"""Roster matching (PLAN.md §5.5) on the fictional roster: variants, collisions, confidence."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from talk_tracker.archive import to_event
from talk_tracker.match import Matcher, render_matches
from talk_tracker.models import Confidence, Institution, RawEvent, Series
from talk_tracker.roster import load_roster

from .conftest import FIXTURES

CHI = ZoneInfo("America/Chicago")
SERIES = Series(
    id="x-colloq",
    name="Example Colloquium",
    type="colloquium",
    url="https://www.example.org/colloquium",
    adapter="ical",
    params={"ics_url": "https://www.example.org/c.ics"},
    domains=["www.example.org"],
)
INST = Institution(id="x", name="X", country="US", timezone="America/Chicago", series=[SERIES])


@pytest.fixture(scope="module")
def matcher():
    return Matcher(load_roster(FIXTURES / "people" / "fictional_group.txt"))


def ev(title="Talk", speaker_raw=None, abstract=None):
    raw = RawEvent(
        series_id="x-colloq",
        start=datetime(2026, 9, 14, 16, tzinfo=CHI),
        title=title,
        speaker_raw=speaker_raw,
        abstract=abstract,
    )
    return to_event(raw, SERIES, INST, date(2026, 12, 1))


def found(matcher, event):
    return {m.person: (m.confidence, m.matched_field) for m in matcher.match_event(event)}


H, M, L = Confidence.high, Confidence.medium, Confidence.low


# --------------------------------------------------------------------------- positives


@pytest.mark.parametrize(
    "speaker_raw, person",
    [
        ("Jane Q. Example (Example U)", "Jane Q. Example"),
        ("Jane Example (Example U)", "Jane Q. Example"),  # without middle initial
        ("Rosa Núñez-Ríos", "Rosa Núñez-Ríos"),
        ("Rosa Nunez Rios (Example U)", "Rosa Núñez-Ríos"),  # accents and hyphen dropped
        ("Robin Testcase, Example Lab", "C. Robin Testcase"),  # goes by middle name
        ("Kim O'Mock", "Kim O'Mock"),
    ],
)
def test_full_name_as_speaker_is_high(matcher, speaker_raw, person):
    assert found(matcher, ev(speaker_raw=speaker_raw))[person] == (H, "speakers")


def test_full_name_in_unparsed_speaker_string_is_high(matcher):
    # "Surname, Given" (as Indico's fullName) does not parse as a speaker, but the raw
    # string contains the "Surname, Given" variant
    assert found(matcher, ev(speaker_raw="Example, Jane"))["Jane Q. Example"] == (H, "speaker_raw")
    # a database variant from the roster's variants section
    hit = found(matcher, ev(speaker_raw="SAMPLE-FIXTURE, MARÍA J. (EXAMPLE U)"))
    assert hit["María J. Sample Fixture"] == (H, "speaker_raw")


def test_speaker_from_title_is_high(matcher):
    assert found(matcher, ev("Rosa Núñez-Ríos: Dark matter"))["Rosa Núñez-Ríos"] == (H, "speakers")


def test_full_name_in_title_or_abstract_is_medium(matcher):
    e = ev("Memorial lecture in honour of Jane Example", speaker_raw="Pat Stub (Example U)")
    assert found(matcher, e)["Jane Q. Example"] == (M, "title")
    e = ev("Talk", speaker_raw="Lin Du (U)", abstract="Joint work with Rosa Nunez-Rios.")
    assert found(matcher, e)["Rosa Núñez-Ríos"] == (M, "abstract")


def test_initials_need_plausible_affiliation(matcher):
    assert found(matcher, ev(speaker_raw="J. Example (Fermilab)"))["Jane Q. Example"] == (
        M,
        "speakers",
    )
    assert found(matcher, ev(speaker_raw="J. Example (Example U)"))["Jane Q. Example"] == (
        L,
        "speakers",
    )
    # the person's own institution from the roster counts as plausible
    hit = found(matcher, ev(speaker_raw="R. Testcase (Example State University)"))
    assert hit["C. Robin Testcase"] == (M, "speakers")


def test_best_match_wins(matcher):
    # full name as speaker beats a mention in the abstract
    e = ev("Talk", speaker_raw="Jane Example", abstract="Jane Example")
    assert found(matcher, e)["Jane Q. Example"] == (H, "speakers")
    # initials as speaker (low) lose to the full name in the title (medium); the title is
    # not parsed for speakers because the speaker field already names someone
    e = ev("Jane Example: Talk", speaker_raw="J. Example", abstract="Jane Example")
    assert found(matcher, e)["Jane Q. Example"] == (M, "title")


def test_punctuation_in_raw_text(matcher):
    # colon after a name, affiliation in parentheses or after a slash, in unparsed text
    e = ev("Seminar", speaker_raw="J. EXAMPLE (FERMILAB/KICP)")
    assert found(matcher, e)["Jane Q. Example"] == (M, "speaker_raw")
    e = ev("Talk", speaker_raw="Pat Stub", abstract="Jane Example: an appreciation")
    assert found(matcher, e)["Jane Q. Example"] == (M, "abstract")


# --------------------------------------------------------------------------- negatives


def test_same_surname_other_given_name_is_low(matcher):
    assert found(matcher, ev(speaker_raw="Jim Example (Fermilab)"))["Jane Q. Example"] == (
        L,
        "speakers",
    )


def test_surname_in_title_alone_is_not_a_match(matcher):
    assert found(matcher, ev("Example-based methods for detectors", speaker_raw="Lin Du")) == {}


def test_known_different_person_is_not_matched(matcher):
    assert "Tom Placeholder" not in found(matcher, ev(speaker_raw="Tim Placeholder (Example U)"))
    assert "Lee Dummy" not in found(matcher, ev(speaker_raw="Lea Dummy"))


def test_collision_downgrades_initials_unless_affiliation(matcher):
    # "T. Placeholder" is also how "Tim Placeholder" / "Thomas R. Placeholder" appear
    assert found(matcher, ev(speaker_raw="T. Placeholder (Example U)"))["Tom Placeholder"] == (
        L,
        "speakers",
    )
    assert found(matcher, ev(speaker_raw="T. Placeholder (Fermilab)"))["Tom Placeholder"] == (
        M,
        "speakers",
    )


def test_collision_named_in_text_downgrades(matcher):
    e = ev("Talk", speaker_raw="Pat Stub (U)", abstract="With Tim Placeholder and Tom Placeholder")
    assert found(matcher, e)["Tom Placeholder"] == (L, "abstract")


def test_initials_form_listed_as_collision_still_counts_with_affiliation():
    # a not: entry that is just the person's own initials form ("J. Example" used by
    # someone else) is a collision, not a different person: medium with a plausible
    # affiliation, low without
    from talk_tracker.models import Roster, RosterEntry

    roster = Roster(
        entries=[RosterEntry(name="Jane Example", role="member", **{"not": ["J. Example"]})]
    )
    m = Matcher(roster)
    assert found(m, ev(speaker_raw="J. Example (Fermilab)"))["Jane Example"] == (M, "speakers")
    assert found(m, ev(speaker_raw="J. Example (Example U)"))["Jane Example"] == (L, "speakers")
    raw_only = ev(speaker_raw="J. EXAMPLE, FERMILAB")  # not parsed: raw-text path
    assert found(m, raw_only)["Jane Example"] == (M, "speaker_raw")


def test_database_order_forms(matcher):
    hit = found(matcher, ev(speaker_raw="Testcase, C. Robin"))
    assert hit["C. Robin Testcase"] == (H, "speaker_raw")
    hit = found(matcher, ev(speaker_raw="Example, J. (Fermilab)"))
    assert hit["Jane Q. Example"] == (M, "speaker_raw")


def test_initials_inside_a_longer_name_do_not_match(matcher):
    # all caps: not parsed as a speaker, so only the raw-text search applies; "j example"
    # occurs inside "ana j example", which is a different person
    assert "Jane Q. Example" not in found(matcher, ev(speaker_raw="ANA J. EXAMPLE, FERMILAB"))


def test_min_confidence_filter_and_render(matcher):
    events = [ev(speaker_raw="Jane Example"), ev(speaker_raw="Jim Example")]
    assert [m.person for _, m in matcher.match(events, Confidence.medium)] == ["Jane Q. Example"]
    assert len(matcher.match(events)) == 2
    table = render_matches(matcher.match(events), {"x-colloq": "Example Colloquium"})
    assert "| 2026-09-14 | Example Colloquium | Jane Q. Example | member | high |" in table
