"""Roster matching (PLAN.md §5.5): which archived talks were given by group members.

For each event and person, the fields are searched in order: parsed ``speakers``, the raw
speaker string, the title, the abstract. All text is normalised like the roster's name
variants (``roster.normalize_name``: accents stripped, case folded, hyphens and dots as
spaces). The best match per (event, person) is kept.

Confidence:

* **high**: a full-name variant in a speaker field (``speakers`` or ``speaker_raw``);
* **medium**: a full-name variant in the title or abstract; or initial(s) + surname in a
  speaker field with a plausible affiliation;
* **low**: initial(s) + surname without a plausible affiliation, or the surname alone as a
  parsed speaker's surname. Low matches belong in a "needs review" list only.

A plausible affiliation is one of :data:`DEFAULT_AFFILIATIONS` or the person's own
``institution`` from the roster, found in the speaker's affiliation (parsed speakers) or
in the raw speaker string.

Known collisions (the roster's ``not:`` names): if the matched form is also a form of one
of those names, the match drops to **low** unless the affiliation is plausible; a speaker
whose name is exactly one of those names is not matched at all.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .models import Confidence, Event, Match, Roster, RosterEntry
from .roster import name_variants, normalize_name

#: Institutions where group members work (PLAN.md §5.5); matched as normalised phrases.
DEFAULT_AFFILIATIONS: tuple[str, ...] = (
    "fermilab",
    "fnal",
    "fermi national accelerator laboratory",
    "university of chicago",
    "uchicago",
    "kicp",
    "kavli institute for cosmological physics",
    "northwestern",
    "ciera",
)

_RANK = {Confidence.high: 3, Confidence.medium: 2, Confidence.low: 1}
_FIELD_ORDER = ("speakers", "speaker_raw", "title", "abstract")


_PUNCT = re.compile(r"[^\w\s'’]")


def norm_text(text: str | None) -> str:
    """Normalise free text like a name variant; all punctuation but apostrophes separates."""
    return normalize_name(_PUNCT.sub(" ", (text or "").replace("’", "'")))


def _contains(haystack: str, phrase: str) -> int:
    """Index of ``phrase`` as whole words in normalised ``haystack``, or -1."""
    # the padded match starts at the space before the phrase, which is the phrase's
    # own index in the unpadded haystack
    return f" {haystack} ".find(f" {phrase} ")


def _starts_name(haystack: str, index: int) -> bool:
    """True unless the token before ``index`` is a word (part of a longer name)."""
    before = haystack[:index].split()
    return not before or len(before[-1]) == 1


@dataclass(frozen=True)
class Person:
    entry: RosterEntry
    full: frozenset[str]
    initials: frozenset[str]
    surname: str
    #: normalised forms (full and initials) of the person's known collisions
    collisions: frozenset[str]
    #: normalised names of the collisions as written that are not also forms of this
    #: person's own name ("Tim Placeholder" for "Tom Placeholder", but not "T. Placeholder")
    others: frozenset[str]
    affiliations: tuple[str, ...]

    @classmethod
    def from_entry(cls, e: RosterEntry, affiliations: Sequence[str]) -> Person:
        v = name_variants(e.name, e.variants)
        collisions: set[str] = set()
        for other in e.not_:
            ov = name_variants(other)
            collisions |= ov.full | ov.initials
        affs = [norm_text(a) for a in affiliations]
        if e.institution:
            affs.append(norm_text(e.institution))
        return cls(
            entry=e,
            full=v.full,
            initials=v.initials,
            surname=normalize_name(e.name).split()[-1],
            collisions=frozenset(collisions),
            others=frozenset(norm_text(o) for o in e.not_) - v.full - v.initials,
            affiliations=tuple(dict.fromkeys(a for a in affs if a)),
        )

    def plausible(self, text: str | None) -> str | None:
        """The first plausible affiliation found in ``text``, if any."""
        norm = norm_text(text)
        return next((a for a in self.affiliations if _contains(norm, a) >= 0), None)


@dataclass(frozen=True)
class _Hit:
    confidence: Confidence
    field: str
    text: str
    reason: str


class Matcher:
    def __init__(self, roster: Roster, affiliations: Sequence[str] = DEFAULT_AFFILIATIONS):
        self.people = [Person.from_entry(e, affiliations) for e in roster.entries]

    # ------------------------------------------------------------------ per field

    def _collision(self, p: Person, form: str, hit: _Hit, aff_text: str | None) -> _Hit:
        if form not in p.collisions or hit.confidence is Confidence.low:
            return hit
        if p.plausible(aff_text):
            return hit
        return _Hit(Confidence.low, hit.field, hit.text, hit.reason + "; known name collision")

    def _speakers(self, p: Person, e: Event) -> _Hit | None:
        best = None
        for s in e.speakers:
            name = norm_text(s.name)
            if name in p.others:
                continue  # a known different person
            aff = p.plausible(s.affiliation)
            if name in p.full:
                hit = _Hit(Confidence.high, "speakers", s.name, "full name as speaker")
            elif name in p.initials:
                conf = Confidence.medium if aff else Confidence.low
                why = (
                    f"initials + surname as speaker; affiliation {aff}"
                    if aff
                    else ("initials + surname as speaker; no plausible affiliation")
                )
                hit = _Hit(conf, "speakers", s.name, why)
            elif name.split()[-1] == p.surname:
                hit = _Hit(Confidence.low, "speakers", s.name, "surname only")
            else:
                continue
            hit = self._collision(p, name, hit, s.affiliation)
            if best is None or _RANK[hit.confidence] > _RANK[best.confidence]:
                best = hit
        return best

    def _text(self, p: Person, field: str, text: str | None) -> _Hit | None:
        if not text:
            return None
        norm = norm_text(text)
        # the field also names a known different person: a match here is ambiguous
        ambiguous = any(_contains(norm, o) >= 0 for o in p.others)
        speaker_field = field == "speaker_raw"
        for form in sorted(p.full, key=len, reverse=True):
            if _contains(norm, form) >= 0:
                conf = Confidence.high if speaker_field else Confidence.medium
                hit = _Hit(conf, field, text, f"full name in {field}")
                if ambiguous and not (speaker_field and p.plausible(text)):
                    hit = _Hit(Confidence.low, field, text, hit.reason + "; known name collision")
                return self._collision(p, form, hit, text if speaker_field else None)
        if not speaker_field:
            return None
        for form in sorted(p.initials, key=len, reverse=True):
            i = _contains(norm, form)
            if i >= 0 and _starts_name(norm, i):
                aff = p.plausible(text)
                conf = Confidence.medium if aff else Confidence.low
                why = f"initials + surname in {field}" + (f"; affiliation {aff}" if aff else "")
                return self._collision(p, form, _Hit(conf, field, text, why), text)
        return None

    # ------------------------------------------------------------------ public

    def match_event(self, e: Event) -> list[Match]:
        out = []
        for p in self.people:
            hits = [
                self._speakers(p, e),
                self._text(p, "speaker_raw", e.speaker_raw),
                self._text(p, "title", e.title),
                self._text(p, "abstract", e.abstract),
            ]
            found = [h for h in hits if h is not None]
            if not found:
                continue
            best = max(found, key=lambda h: (_RANK[h.confidence], -_FIELD_ORDER.index(h.field)))
            out.append(
                Match(
                    event_id=e.event_id,
                    person=p.entry.name,
                    role=p.entry.role,
                    confidence=best.confidence,
                    matched_field=best.field,
                    matched_text=best.text[:200],
                    reason=best.reason,
                )
            )
        return out

    def match(
        self, events: Iterable[Event], min_confidence: Confidence = Confidence.low
    ) -> list[tuple[Event, Match]]:
        out = []
        for e in events:
            for m in self.match_event(e):
                if _RANK[m.confidence] >= _RANK[min_confidence]:
                    out.append((e, m))
        return out


def render_matches(pairs: list[tuple[Event, Match]], series_names: dict[str, str]) -> str:
    lines = [
        "| date | series | person | role | confidence | field | reason | url |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for e, m in pairs:
        cells = [
            e.start.date().isoformat(),
            series_names.get(e.series_id, e.series_id),
            m.person,
            str(m.role),
            str(m.confidence),
            m.matched_field,
            m.reason,
            e.url,
        ]
        lines.append("| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |")
    return "\n".join(lines) + "\n"


__all__ = ["DEFAULT_AFFILIATIONS", "Matcher", "Person", "norm_text", "render_matches"]
