# talk-tracker

Finds talks given by members of a research group at physics and astronomy colloquia and
seminars, by reading the public calendars of seminar series, and produces a monthly
"Invited Talks" list. See [PLAN.md](PLAN.md) for the design and milestones.

Status: **M3 complete (archive + matching)**: `scrape` merges events into the archive
(`data/events/`), speakers are parsed from speaker fields and titles, and `match` finds
roster members with high/medium/low confidence. **M2 complete (adapters)**: live fixtures
for all 24 active supported series; Michigan and Princeton/IAS are unsupported (Cloudflare
challenges). **M1 complete (pilot survey)**: 35 series at 10 institutions, 25 with sources
confirmed against the live sites, 10 unsupported (see [docs/survey.md](docs/survey.md)).
`report`, `check`, `backfill` and `evaluate` (M4) are stubs that exit with status 2.

## Install

```sh
pip install -e '.[dev]'
pytest
```

Requires Python ≥ 3.11.

## Usage

```sh
talk-tracker validate                          # check registry/institutions/*.yaml
talk-tracker validate --roster private/group.txt  # ...and a roster (prints counts only)
talk-tracker domains [--active-only]           # hosts the scraper will contact
talk-tracker list                              # registry as a markdown table
talk-tracker probe [--series ID] [--unverified] [--json out.json]  # detect platform/feeds (network)
talk-tracker scrape [--series ID] [--from D --to D] [--events out.jsonl]  # fetch; update data/events, run log in data/runs
talk-tracker scrape ... --no-archive --no-log  # fetch and report only (diagnosis)
talk-tracker capture [--series ID] [--from D --to D]   # record fixtures to tests/fixtures/live
talk-tracker match --roster private/group.txt [--from D --to D] [--min-confidence medium]  # terminal only
```

`match` prints the archived talks whose speakers match the roster. Its output names group
members, so it is for the terminal (or a file under `private/`), never for the repository.

## Archive

`data/events/YYYY-MM.jsonl` holds one JSON record per event (PLAN.md §4.3), partitioned by
the month of the event in its institution's time zone and sorted by start time. Each scrape
adds new events, advances `last_seen` on events it sees again, and replaces the content of
edited listings (setting `last_changed`). Events that disappear from a source stay in the
archive. Repeating a scrape on the same day leaves the files unchanged.

`probe` fetches each series page and the feeds it finds, sequentially, at most one request
per host every 2 s, respecting `robots.txt` (public calendar feeds such as Google
Calendar `…/public/basic.ics` are exempt; see PLAN.md §0.8). It prints a table comparing the registry's
adapter with the suggested one (⚠ marks a disagreement).

The registry directory defaults to `./registry`; override with `--registry DIR` or
`$TALK_TRACKER_REGISTRY`.

## Registry

One YAML file per institution in `registry/institutions/`, named `<id>.yaml`, validated
against `registry/schema.json` (format in PLAN.md §4.1). Rules beyond the schema:

* series ids start with `<institution id>-` and are unique across the registry;
* every `http(s)` URL inside `params` must be on a host listed in that series' `domains`
  (the fetcher refuses unlisted hosts);
* `adapter: unsupported` requires a reason in `notes`;
* `invited` defaults to true for `colloquium`, `seminar` and `lecture`, false for `other`.

## Rosters (people data)

**No roster is stored in this repository.** It is supplied at run time with `--roster PATH`
(`-` for stdin), either as the group's "Group Members" text (bulleted names under headings
such as `Current Group Members:`, `Joint Appointments:`, `Affiliated Postdocs:`,
`Affiliated Students:`, `Former Members:`, `Known Name Conflicts:`) or as YAML/JSON
(PLAN.md §4.2). Keep it in `private/` at the repo root, which is gitignored as a whole, or
outside the repo. `.gitignore` also excludes `roster*`, `*.roster.*`, `members*` and
`known_talks*` files, and `tests/test_no_people_data.py` fails if a checksum-valid ORCID iD
other than the fictional test ones appears in the repository.

Name variants are generated from the name as written: without initials, `Surname, Given`
order, and initial forms. The surname is taken to be the last token; compound surnames
written without a hyphen need explicit `variants` in a YAML roster.
