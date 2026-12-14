"""Speaker parsing (PLAN.md §5.3): who gives a talk, and from where.

Sources differ in where they put the speaker:

* a speaker field (``RawEvent.speaker_raw``): ``"Jane Example (Example U)"``,
  ``"Jane Example, Example U"``, several people joined by ``;``, ``/``, ``&`` or ``and``;
* only the title: ``"Jane Example: Talk title"``, ``"Physics Colloquium with Jane Example:
  Talk title"``, ``"Speaker: Jane Example (Example U) – Title: Talk title"``,
  ``"Colloquium: Jane Example: \\"Talk title\\""``, ``"Monday Colloquium: Prof. Jane
  Example, Example U"``, ``"Soft Matter Seminar - Jane Example (Example U)"``,
  ``"Talk by Jane Example"``.

:func:`parse_speakers` returns the people it can identify; candidates must look like a
personal name (:func:`looks_like_name`), so a title such as "Dark Matter: A Review" is not
taken for a speaker. A series may set ``params.speaker_pattern``, a regular expression
with a named group ``speaker`` (and optionally ``affiliation``), applied to the title
before the built-in patterns.

Parsing is best effort. Matching (``match.py``) also searches the raw speaker string, the
title and the abstract, so a parsing miss lowers a match's confidence but does not hide it.
"""

from __future__ import annotations

import re

from .models import RawEvent, Series, Speaker

# --------------------------------------------------------------------------- names

_PARTICLES = frozenset(
    "van von der den de del della da di du la le y i bin ibn al dos das ter ten st".split()
)
#: Capitalised words that start titles and never personal names.
_TITLE_WORDS = frozenset(
    """the a an of on in for from to and with at by into about beyond towards toward what
    why how when where is are new our its this that no""".split()
)
#: Event words: "Monday Colloquium", "Thanksgiving Week".
_EVENT_WORDS = frozenset(
    """colloquium colloquia seminar seminars lecture lectures talk talks series week workshop
    symposium meeting club lunch tea coffee discussion special joint memorial
    cancelled canceled postponed rescheduled holiday break""".split()
)
#: Topic words in title-case titles ("Dark Matter: A Review"). Words that are also common
#: surnames (Black, Field, Star, Young, Wave) are deliberately left out.
_TOPIC_WORDS = frozenset(
    """dark matter energy universe cosmic cosmology cosmological quantum physics gravity
    neutrino neutrinos galaxy galaxies planets exoplanets review results overview update
    introduction frontier frontiers future theory experiment experiments detector detectors
    survey surveys search searches dynamics structure formation evolution measurement
    measurements science sciences astrophysics astronomy""".split()
)
_STOP = _TITLE_WORDS | _EVENT_WORDS | _TOPIC_WORDS
#: Words that mark an organisation, not a person ("Harvard University", "NASA Goddard").
_INSTITUTION = frozenset(
    """university univ institute inst laboratory lab labs laboratories center centre college
    observatory school department dept academy nasa telescope collaboration group""".split()
)
_HONORIFICS = re.compile(r"^(?:prof(?:essor)?|dr|mr|ms|mrs)\.?\s+", re.I)
_INITIAL = re.compile(r"^(?:[^\W\d_]\.)+$|^[^\W\d_]$")
_WORD = re.compile(r"^[^\W\d_][^\W\d_'’\-]*(?:['’\-][^\W\d_]+)*\.?$")


def _name_token(tok: str) -> bool:
    if tok in _PARTICLES:  # lowercase particles only: "Du", "Le" are surnames too
        return True
    if _INITIAL.match(tok):
        return tok[0].isupper()
    if not _WORD.match(tok) or not tok[0].isupper():
        return False
    letters = [c for c in tok if c.isalpha()]
    return not (len(letters) > 1 and all(c.isupper() for c in letters))  # "TBA", "CMS"


def looks_like_name(text: str) -> bool:
    """2–6 tokens, each a capitalised word, an initial or a surname particle."""
    tokens = text.split()
    if not 2 <= len(tokens) <= 6:
        return False
    if tokens[0] in _PARTICLES or tokens[-1] in _PARTICLES or _INITIAL.match(tokens[-1]):
        return False
    # initials with a dot ("A.", "I.") are never the article "a" or the pronoun "i"
    words = {t.casefold().rstrip(",") for t in tokens if not re.fullmatch(r"\w\.", t)}
    if words & _STOP or words & _INSTITUTION:
        return False
    return all(_name_token(t) for t in tokens)


_PLACEHOLDER = re.compile(r"^(?:TBA|TBD|TBC)\b[\s:,\-–—]*")


def _clean_name(text: str) -> str:
    text = " ".join(text.split()).strip(" ,;:-–—\"“”'")
    return _HONORIFICS.sub("", _PLACEHOLDER.sub("", text))


# --------------------------------------------------------------------------- speaker strings

_PEOPLE_SEP = re.compile(r"\s*;\s*|\s+/\s+|\s+&\s+|,?\s+and\s+")


def _split_top_level(text: str, sep: re.Pattern[str]) -> list[str]:
    """Split on ``sep`` outside parentheses."""
    out, depth, start, i = [], 0, 0, 0
    while i < len(text):
        c = text[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth = max(depth - 1, 0)
        elif depth == 0:
            m = sep.match(text, i)
            if m and m.end() > i:
                out.append(text[start:i])
                start = i = m.end()
                continue
        i += 1
    out.append(text[start:])
    return [p.strip() for p in out if p.strip()]


def _one(piece: str) -> list[Speaker]:
    """``"Name (Aff)"``, ``"Name, Aff"``, ``"Name, Aff (note)"``, ``"Name, Name"`` or ``"Name"``."""
    head, paren = piece, None
    cut = piece.find("(")
    if cut > 0 and piece.endswith(")"):  # one trailing parenthetical, possibly nested
        head, paren = piece[:cut], piece[cut + 1 : -1].strip() or None
    parts = [_clean_name(p) for p in head.split(",")]
    parts = [p for p in parts if p]
    if not parts:
        return []
    if len(parts) > 1 and all(looks_like_name(p) for p in parts):
        return [Speaker(name=p, affiliation=paren) for p in parts]  # list of people
    if not looks_like_name(parts[0]):
        return []
    aff = ", ".join(parts[1:]) or paren
    return [Speaker(name=parts[0], affiliation=aff)]


def split_speakers(raw: str | None) -> list[Speaker]:
    """People named in a speaker string; pieces that are not names are dropped."""
    if not raw:
        return []
    out: list[Speaker] = []
    for piece in _split_top_level(" ".join(raw.split()), _PEOPLE_SEP):
        people = _one(piece)
        if people:
            out += people
        elif out and out[-1].affiliation:  # "Name, Lab A and University B"
            last = out[-1]
            out[-1] = Speaker(name=last.name, affiliation=f"{last.affiliation} and {piece}")
    return out


# --------------------------------------------------------------------------- titles

_KIND = r"(?:Colloquium|Colloquia|Seminar|Lecture|Talk)s?"
_TITLE_PATTERNS = [
    re.compile(r"^Speakers?:\s*(?P<speaker>.+?)\s+[–—-]\s+Title:", re.I),
    re.compile(rf"\b{_KIND}\s+with\s+(?P<speaker>[^:]+?)\s*:"),
    re.compile(rf"^[^:]*\b{_KIND}\s*:\s*(?P<speaker>[^:\"“]+?)\s*(?::|\s[-–—]\s|\s(?=[\"“]))"),
    re.compile(rf"^[^:]*\b{_KIND}\s*:\s*(?P<speaker>[^:\"“]+?)\s*$"),
    re.compile(rf"^.*\b{_KIND}(?:\s+-\s+|\s*[–—]\s*)(?P<speaker>.+?)\s*$"),
    re.compile(r"^Talk by\s+(?P<speaker>.+?)\s*$", re.I),
    re.compile(r"^(?P<speaker>[^:]{3,80}?)\s*:\s*\S"),
]


def speakers_from_title(title: str, pattern: str | None = None) -> list[Speaker]:
    """People named in a title, using ``pattern`` first, then the built-in patterns."""
    patterns = ([re.compile(pattern)] if pattern else []) + _TITLE_PATTERNS
    for pat in patterns:
        m = pat.search(title)
        if not m or not m.groupdict().get("speaker"):
            continue
        people = split_speakers(m.group("speaker"))
        if people:
            aff = m.groupdict().get("affiliation")
            if aff and len(people) == 1 and not people[0].affiliation:
                people = [Speaker(name=people[0].name, affiliation=aff.strip())]
            return people
    return []


def parse_speakers(raw: RawEvent, series: Series | None = None) -> list[Speaker]:
    """Speakers of one event: the speaker field if it names anyone, else the title."""
    people = split_speakers(raw.speaker_raw)
    if people:
        return people
    pattern = series.params.get("speaker_pattern") if series is not None else None
    return speakers_from_title(raw.title, pattern)


__all__ = ["looks_like_name", "parse_speakers", "speakers_from_title", "split_speakers"]
