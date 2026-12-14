# talk-tracker — Build Plan

Status: v1.11 (2026-12-14) — development moved to Claude Code (§9); decisions in §0; M0–M3 complete: 25 supported series (24 active, all with live fixtures), 10 unsupported (all of Michigan and Princeton/IAS: Cloudflare challenges); archive, speaker parsing and roster matching in place (see §12). Next: M4. Owner: Fermilab DM & DE group (`fnal-cpc/talk-tracker`).

## 0. Resolved decisions (2026-10-06)

1. **Scope:** the 10 pilot institutions only (§6). Expansion to ~50 later.
2. **No conference talks** in v1. Indico is used only where a *seminar/colloquium series* is hosted on Indico (e.g. lab seminar series), not for conference agendas.
3. **No LLM API key.** The `llm` adapter is dropped from v1; bespoke pages use the `html` (CSS selectors) or `browser` (Playwright) adapters, or are marked `unsupported`.
4. **Public repository** (`fnal-cpc/talk-tracker`). The event archive therefore contains only publicly posted event information; no login-protected pages are scraped.
5. **Affiliated students and postdocs are included** in the roster and in reports, labeled with their role.
6. **No roster in the repository.** The package is people-agnostic: the roster is supplied at run time, exported from the group's "Group Members" doc (or the header of the Previous Reports Google Doc) to `private/` (gitignored as a whole) or a file outside the repository. The repo contains no names, ORCIDs, or name-collision lists of real people. Tests use fictional names.

7. **Sites that refuse automated clients** (HTTP 403; decided 2026-10-07): use another source for the same series when one exists (e.g. a central calendar feed); otherwise mark the series `unsupported` with the reason. No user-agent spoofing.
8. **robots.txt exception for public calendar feeds** (decided 2026-10-07): published iCalendar feeds meant for calendar subscriptions (Google Calendar `/calendar/ical/<id>/public/{basic,full}.ics`, Outlook published `…/calendar.ics`) are fetched even when the host's robots.txt disallows them. The exception is limited to those URL shapes (`talk_tracker.policy`); rate limits and the project user agent still apply.

## 1. Goal

Find talks given by members of the Fermilab Dark Matter & Dark Energy group (and affiliated postdocs/students) at physics and astronomy colloquia and seminars across research institutions (10 in the pilot; ~50 eventually), and produce a monthly list in the format used by the group's monthly reports:

```
* Invited Talks:
  * <Speaker>, <Colloquium|Seminar|Invited talk>, <Series>, <Institution> — <date>, <URL>
```

Success is measured by **recall** against talks already known from previous monthly reports, and **precision** of roster matches (few false positives from name collisions).

### Non-goals (for now)
- Automatic monthly report generation (literature search, news) — handled separately by the Claude project workflow.
- Unattended scheduling — added in a later milestone (GitHub Actions), not required for v1.
- Capturing every talk in the world; we target series where the group is likely to be invited.

## 2. Key design decisions

| Decision | Choice | Reason |
|---|---|---|
| Language | Python ≥ 3.11 | Ecosystem for iCal/HTML parsing; group familiarity |
| Unit of configuration | **Seminar series**, not institution | Institutions host several relevant series on different platforms |
| Scraping strategy | **One adapter per platform**, configured per series | University calendars run on a handful of platforms with structured feeds; avoids one scraper per site |
| Storage | Append-only JSON Lines in the repo (`data/events/`) | Diffable, versioned in git, no database server |
| Accumulation | Scrape repeatedly (weekly once automated) and keep everything ever seen | Many department pages drop past events |
| Matching | Full-name match against roster variants; weak matches flagged, never silently accepted | Same-name collisions were frequent in the literature search |
| People data | Roster and known-talk lists are run-time inputs, never committed | Keeps the public repo people-agnostic; single source of truth stays in the group's own docs |
| "Invited" | Derived from series type (colloquium/seminar ⇒ invited) | Satisfies the report's requirement to state why a talk is invited |
| LLM extraction | Not in v1 (no API key) | Revisit if a key becomes available; would reduce per-site parser effort for bespoke HTML |

## 3. Repository layout

```
talk-tracker/
├── PLAN.md
├── README.md
├── pyproject.toml
├── registry/
│   ├── schema.json                # JSON Schema for institution files
│   └── institutions/
│       ├── uchicago.yaml
│       ├── fnal.yaml
│       └── ...
├── src/talk_tracker/
│   ├── __init__.py
│   ├── cli.py                     # entry point: `talk-tracker ...`
│   ├── models.py                  # Series, RawEvent, Event, Match (pydantic)
│   ├── registry.py                # load/validate registry; list domains
│   ├── fetch.py                   # HTTP client: rate limit, robots.txt, caching, retries
│   ├── adapters/
│   │   ├── base.py                # Adapter protocol
│   │   ├── ical.py                # .ics feeds (Google Calendar, Trumba, Drupal, etc.)
│   │   ├── localist.py            # Localist JSON API
│   │   ├── tribe.py               # WordPress "The Events Calendar" REST API
│   │   ├── indico.py              # Indico HTTP export API (seminar series only)
│   │   ├── rss.py                 # RSS/Atom event feeds
│   │   ├── html.py                # CSS-selector-configured HTML scraping
│   │   └── browser.py             # Playwright for JS-rendered pages (optional)
│   ├── parse.py                   # split "Speaker (Affil): Title" strings, date handling
│   ├── archive.py                 # upsert into data/events/*.jsonl, dedupe
│   ├── roster.py                  # parse a roster supplied at run time (see §4.2)
│   ├── match.py                   # roster matching with confidence levels
│   ├── report.py                  # monthly report rendering (markdown)
│   └── health.py                  # per-series status, staleness detection
├── data/
│   ├── events/YYYY-MM.jsonl       # archive, partitioned by event month
│   └── runs/YYYY-MM-DDTHHMM.json  # run logs: per-series status/counts/errors
├── tests/
│   ├── fixtures/<series_id>/...   # saved .ics/.json/.html responses
│   ├── test_adapters.py
│   ├── test_parse.py
│   ├── test_match.py
│   └── test_registry.py
└── .github/workflows/
    ├── ci.yml                     # lint + tests on PR
    └── scrape.yml                 # (milestone 6) weekly scrape + commit
```

## 4. Data model

### 4.1 Registry (one YAML file per institution)

```yaml
id: uchicago
name: University of Chicago
country: US
timezone: America/Chicago
series:
  - id: uchicago-physics-colloquium
    name: Physics Colloquium
    type: colloquium            # colloquium | seminar | lecture | other  (conference: not in v1)
    invited: true               # default derived from type; override if needed
    url: https://...            # human-facing page (evidence link)
    adapter: localist           # ical | localist | tribe | indico | rss | html | browser
    params:                     # adapter-specific
      base_url: https://...
      group: physics
      keyword: colloquium
    domains: [events.uchicago.edu]
    keeps_past_events: unknown  # true | false | unknown (determined during survey)
    active: true
    verified: false             # true once the feed/adapter is confirmed live (talk-tracker probe)
    notes: ""
```

`talk-tracker domains` prints the union of all `domains` (for the network allowlist and for the fetcher's own allowlist).

### 4.2 Roster (supplied at run time, never committed)

The roster is an **input**, passed with `--roster PATH` (or `-` for stdin). Scraping does not need it: the archive stores *all* events from registered series, and matching happens only at report time. `.gitignore` excludes the whole `private/` directory, where the roster is kept (e.g. `private/group.txt`), as well as `roster*`, `*.roster.*`, `members*` and `known_talks*` files anywhere, to prevent accidental commits.

Accepted formats:

1. **Group-Members text** (the format of the project doc / Google Doc header), parsed directly so the doc can be exported and passed as-is:
   ```
   Current Group Members:
   * Firstname Lastname (0000-0000-0000-0000)
   Joint Appointments:
   * Firstname Lastname (Institution; 0000-0000-0000-0000)
   Former Members: ...
   Affiliated Postdocs: ...
   Affiliated Students: ...
   ```
   Section headings map to roles (`member`, `joint`, `former`, `postdoc`, `student`). Name variants are generated automatically (full name, first initial + surname, with/without middle initials, hyphen/space and accent variants).
2. **YAML/JSON** for richer input when needed:
   ```yaml
   - name: Firstname Lastname
     role: student
     orcid: 0000-0000-0000-0000      # optional
     variants: ["F. Lastname"]       # optional, added to generated variants
     associated_with: ["Other Member"]  # optional, report annotation only
     not: ["Firstname2 Lastname"]    # optional, known different people (collisions)
   ```

Typical use: export the "Group Members" doc to `private/group.txt` and pass it with `--roster private/group.txt`. (Before the move to Claude Code, the doc lived in the Claude project's context and was exported to a temporary file per session.)

### 4.3 Event (archive record)

Amended in M3 (see §12): `speakers` (list of name + affiliation) replaces `speaker_name`/`speaker_affiliation`; the id uses the source uid when there is one; `first_seen`/`last_seen` are dates and `last_changed` is added. `src/talk_tracker/models.py` is authoritative.

| Field | Notes |
|---|---|
| `event_id` | sha1(series_id + start date + normalized title) — stable across scrapes |
| `series_id`, `institution_id` | from registry |
| `start` | timezone-aware ISO 8601 |
| `speaker_raw`, `speaker_name`, `speaker_affiliation` | raw string kept for audit; parsed fields may be null |
| `title`, `abstract` | abstract truncated to e.g. 2000 chars |
| `url` | event page if available, else series page |
| `adapter` | which adapter produced it |
| `first_seen`, `last_seen` | scrape timestamps; `last_seen` shows whether the event later disappeared |
| `content_hash` | detect edits (e.g. speaker changes, cancellations) |
| `cancelled` | if the source marks it |

## 5. Components

### 5.1 Fetcher (`fetch.py`)
- Standard-library HTTP client (`urllib`; httpx was not needed) with per-domain rate limit (default 1 request / 2 s), timeouts, 3 retries with backoff on network errors, 429 and 5xx.
- Respects `robots.txt`, except for public calendar feeds (§0.8, `talk_tracker.policy`); identifies itself with a user agent that names the project and repo URL.
- Refuses domains not listed in the registry (its own allowlist).
- Response stores: `--cache` (development cache in `.cache/http`), `capture` (records fixtures to `tests/fixtures/live/<series>/`), and `ReplayFetcher` (offline tests; fails on unknown URLs).

### 5.2 Adapters
Each adapter implements `fetch(series, start, end) -> list[RawEvent]` and raises a typed error on failure (recorded in the run log; never silently returns nothing).

| Adapter | Source | Notes |
|---|---|---|
| `ical` | `.ics` URL | `icalendar` + `recurring-ical-events`; covers Google Calendar, Trumba, many Drupal sites |
| `localist` | `/api/2/events?start=&end=&group_id=&keyword=` | JSON; common at US universities |
| `tribe` | `/wp-json/tribe/events/v1/events?start_date=&end_date=` | WordPress "The Events Calendar" |
| `indico` | `/export/categ/<id>.json?from=&to=` | Seminar series hosted on Indico only; skip categories needing auth |
| `rss` | RSS/Atom | Fallback for feeds without dates in structured form |
| `html` | CSS selectors in `params` | For static pages; selectors for item, date, speaker, title, link |
| `browser` | Playwright + `html` selectors | JS-rendered pages; Chromium already available |
| `planitpurple` | `/xmlfeed?cal=<id>&start=mm-dd-yyyy&end=mm-dd-yyyy` | Northwestern PlanIt Purple (added in M1); `archive=1` reaches 4 years back |

### 5.3 Parsing (`parse.py`)
- Many feeds put speaker and affiliation in the title (e.g. `"Colloquium: Jane Doe (MIT) – Dark Matter..."`). Ordered list of regex patterns plus a per-series override pattern in `params.speaker_pattern`.
- Date normalization to the series timezone; handle all-day events and missing times.

### 5.4 Archive (`archive.py`)
- Upsert by `event_id`; update `last_seen`, keep `first_seen`; record content changes.
- Partition files by event month; keep files sorted for clean diffs.

### 5.5 Matching (`match.py`)
- Normalize: Unicode NFKD, strip accents, lowercase, unify hyphens/spaces.
- Search `speaker_name`, then `speaker_raw`, then `title`/`abstract` (speaker often only in text).
- Confidence:
  - **high**: full-name variant match in speaker field.
  - **medium**: full-name match in title/abstract, or initial + surname in speaker field with a plausible affiliation (Fermilab, UChicago, Northwestern, KICP, etc.).
  - **low**: surname-only or initial + surname with no affiliation; listed only in a "needs review" section.
- Known collisions supplied in the roster input (`not:`) force downgrade to low unless the affiliation matches.

### 5.6 Report (`report.py`)
`talk-tracker report --month 2026-09` produces markdown:
```
* Invited Talks:
  * Jane Example, Colloquium, Physics Colloquium, University X — 2026-09-12 [high] <url>
  * Sam Sample (student), Seminar, Astro Seminar, University Y — 2026-09-20 [high] <url>
* Needs review:
  * ...
```
plus a coverage footer: number of series checked, number failing, number with no events in the month.

### 5.7 Health (`health.py`)
`talk-tracker check` reports, per series: last successful fetch, event count over last 90 days, failures. Flags series with zero events for 60+ days during term time (likely moved feeds).

### 5.8 CLI
```
talk-tracker validate [--roster PATH]      # schema-check registry (and a roster, if given)
talk-tracker domains                       # print allowlist domains
talk-tracker list                          # registry as a markdown table
talk-tracker probe [--series ID] [--json PATH]   # survey: detect platform/feeds of series pages
talk-tracker scrape [--series ID] [--from DATE --to DATE] [--cache] [--events PATH] [--no-archive] [--no-log]   # fetch, update data/events, run log
talk-tracker capture [--series ID] [--from DATE --to DATE] [--out DIR]   # record live fixtures
talk-tracker match --roster PATH [--from DATE --to DATE] [--min-confidence low]   # M3: roster matches (terminal only)
talk-tracker report --month YYYY-MM --roster PATH [--min-confidence medium]
talk-tracker check                         # feed health
talk-tracker backfill --from DATE          # one-off: pull archives where available
talk-tracker evaluate --roster PATH --known PATH   # recall/precision vs known talks
```

## 6. Pilot institution set (10)

Chosen for likelihood that group members are invited; to be revised.

1. University of Chicago (Physics, Astronomy & Astrophysics, KICP)
2. Fermilab (Colloquium, Wine & Cheese, Astrophysics seminars)
3. Northwestern (Physics & Astronomy, CIERA)
4. Stanford / SLAC / KIPAC
5. UC Berkeley / LBNL (Physics, Astronomy, BCCP seminars)
6. Caltech (Physics, Astronomy, TAPIR)
7. Princeton / IAS
8. Harvard / CfA
9. MIT (Physics, MKI)
10. University of Michigan (Physics, Astronomy, LCTP)

For each: identify 2–4 series, the platform, feed URL, whether past events are retained.

**Known gap:** talks recorded in previous reports include non-US venues (e.g. LPSC Grenoble, Kavli/KICC Cambridge). The full ~50 list must include European and South American hosts (CERN, Cambridge, Oxford, Durham, MPIA/MPA/MPP, IAP/LPSC, ICTP-SAIFR, Buenos Aires/Bariloche, etc.) and major conferences via Indico.

## 7. Milestones

| # | Milestone | Deliverable | Exit criterion |
|---|---|---|---|
| M0 | Skeleton | package, CLI stub, models, CI, schema, run-time roster parser | `pytest` and `talk-tracker validate` pass in CI |
| M1 | Pilot survey | 10 institution YAMLs; survey table (series, platform, feed, past-event retention) | Every pilot series has an adapter assignment or is marked `unsupported` with a reason |
| M2 | Adapters | `ical`, `localist`, `tribe`, `indico`, `html` with fixtures and tests | All pilot series with feeds fetch successfully against fixtures; live where the domain is reachable |
| M3 | Archive + matching | `archive.py`, `roster.py`, `match.py`, `parse.py` | Re-running scrape is idempotent; matcher passes collision tests (fictional names) |
| M4 | Report + validation | `report`, `backfill`, `check` | Backfill 12 months on pilot; compare against talks in previous reports; record recall and precision |
| M5 | Scale to ~50 (later) | remaining registry entries; `browser` adapter if needed | ≥ 80 % of registered series fetch successfully; documented list of unsupported series |
| M6 | Automation | `scrape.yml` weekly GitHub Action committing `data/`; failure notifications | Two consecutive unattended weeks without manual intervention |

## 8. Testing strategy
- **Fixtures**: every series gets saved responses in `tests/fixtures/` (captured once live or via manual download). Adapters are tested offline.
- **Parser golden tests**: title strings → expected (speaker, affiliation, title).
- **Matcher tests**: fictional roster in `tests/fixtures/`; positive cases (variants, accents, hyphens, initials) and negative cases (same surname, same initial, `not:` collisions).
- **Roster parser tests**: fictional Group-Members-format text → expected entries and roles.
- **Registry validation**: JSON Schema; domains present; no duplicate IDs.
- **Recall evaluation (M4)**: `talk-tracker evaluate --roster PATH --known PATH` compares the archive with a list of known talks supplied at run time (derived from previous monthly reports; not committed), restricted to venues in the registry.

## 9. Operations
- **Development with Claude Code (from 2026-12-14):** Claude Code runs in a local checkout with normal network access, so it runs `probe`, `capture` and `scrape` itself. Project conventions for it are in `CLAUDE.md`; shared permission rules are in `.claude/settings.json` (network commands, pushes and PR actions ask first; force-push is denied). Until then (M0–M2) development ran in a Claude workspace without access to the sites, and code was delivered as git bundles.
- **Development locally / Actions:** no allowlist; full live runs.
- **Secrets:** none required (no LLM adapter; no authenticated Indico).
- **Etiquette:** low request rates, robots.txt respected (public calendar feeds excepted, §0.8), weekly cadence; no scraping of login-protected pages; no user-agent spoofing (§0.7).

## 10. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Pages drop past events | Weekly accumulation; `keeps_past_events` recorded; backfill where archives exist |
| Speaker not in a structured field | Title/abstract parsing; per-series patterns; full-text roster search |
| Feeds move or break each term | `check` command; failures logged per run; health section in report |
| Name collisions | Full-name matching, affiliation check, known-collision list, review section |
| JS-only calendars | Playwright adapter; mark `unsupported` if cost too high |
| Terms of use / robots.txt | Respect robots.txt; skip disallowed series; low rate |
| Conference talks not captured | Out of scope for v1; continue to find them via web search in the monthly workflow |
| Coverage bias of institution list | Revisit list using venues from previous reports and recall misses |

## 11. Open questions
1. Affiliation of postdocs/students with members (`associated_with`) is optional roster input; if wanted, it should be added to the Group Members doc rather than to this repo.
2. Pilot recall can only be measured on previously reported talks held at pilot venues; talks at other venues or conferences (e.g. the September 2026 talks at LPSC Grenoble and the Kavli Symposium, Cambridge) fall outside the pilot. The size of the usable validation sample is not yet known.

## 12. Progress log

### M0 — skeleton (2026-10-07)
Delivered: package (`src/talk_tracker`), `pyproject.toml` (deps: pydantic, PyYAML, jsonschema; CLI on stdlib `argparse`), models, `registry/schema.json` + three-layer registry validation (JSON Schema → pydantic → cross-file rules), run-time roster parser (Group-Members text, YAML, JSON), adapter protocol, CLI (`validate`, `domains` working; other commands stubbed with exit status 2), CI (ruff + pytest + `talk-tracker validate` on Python 3.11–3.13), 64 tests on fictional data.

Decisions and deviations made during M0:
- `adapter: unsupported` is a schema value (M1 needs it); it requires `notes`.
- Series ids must be prefixed with the institution id; institution files must be named `<id>.yaml`.
- Every http(s) URL in `params` must be on a host in the series' `domains` (keeps the fetcher allowlist complete). The human-facing `url` is exempt.
- `invited` defaults to true for `lecture` as well as `colloquium`/`seminar`.
- `.gitignore`: `roster*` would also have hidden `roster.py`, so `!roster.py` is added; `known_talks*` and `*.known.*` are also ignored. Test fixtures for people live in `tests/fixtures/people/`.
- `tests/test_no_people_data.py` fails on any checksum-valid ORCID iD outside a fictional allowlist, and checks the ignore rules.
- Roster text parser: headings may carry a parenthetical note (e.g. "Known Name Conflicts (…):"); the `Known Name Conflicts` section is parsed into each person's `not:` list; a conflict entry naming an unknown person is an error; ORCID checksums are verified.
- Name variants: full name, name without initials, first spelled given name + surname, "Surname, Given", and initial forms (stored separately as weak evidence). Surname = last token, so unhyphenated compound surnames need explicit `variants`.
- No license chosen yet (`pyproject.toml` has none) — to be decided by the owners before the repo is public.

Checked against the current Group Members doc in a session (not committed): 24 entries parsed (6 member, 4 joint, 5 postdoc, 7 student, 2 former), all ORCID checksums valid, conflict names extracted for 7 people.

### M1 — pilot survey (complete 2026-10-07)
Delivered: 10 institution files (35 series) in `registry/institutions/`, `docs/survey.md` (method, summary, gaps, generated table), `talk-tracker probe` (platform/feed detection on series pages, optional feed checks, markdown + JSON output), `talk-tracker list`.

How the survey was done: the Claude workspace cannot reach university or lab sites from its shell, and its page fetcher returns extracted text without `<head>`/feed links (and sometimes stale copies). Assignments were therefore made from web search and page text. All series are `verified: false`. The exit criterion ("every pilot series has an adapter assignment or is marked unsupported") is met provisionally. M1 is complete once `talk-tracker probe` has been run from a normal network and its results applied.

Decisions and deviations made during M1:
- New registry field `verified` (default false).
- New adapter `planitpurple` (Northwestern), to be implemented in M2 alongside the others.
- A registry series may be a listing page that mixes several named series (e.g. UChicago A&A/KICP colloquia, IAS astrophysics calendar); the per-event series label will need to be parsed in M2.
- KIPAC tea talks and ITC luncheons are registered as `type: other` (not invited by default) so that they show up only for review.
- `html` with `params.list_url` is used as the placeholder where no feed was identified: 24 of 35 series. The probe is expected to move some of them to structured adapters.
- Princeton (Hamilton Colloquium, Astroparticle Seminar, Princeton Astro colloquium page) and MIT (Harris Physics Colloquium, MKI event-type pages) URLs were supplied by the group. MIT MKI was moved from `tribe` to `html` until the probe settles which applies. See `docs/survey.md` for the remaining TBD ids.

M1 probe run (2026-10-07, from a group member's machine):
- 24/35 series verified (7 with structured feeds, 17 `html`). Caltech Astronomy moved to its series iCal feed (`/calendar/ical?series=22`, 36 events).
- 6 series pages return HTTP 403 to automated clients (Harvard Physics and ITC, MIT Physics, Princeton Physics ×2, Michigan Physics and HEP-Astro).
- calendar.google.com disallows public iCal URLs in robots.txt, which affects Harvard Physics (only source is a Google Calendar).
- Probe improvements from this run:
  - the registry-configured source is always checked, even when the page fails;
  - WordPress site/comment feeds and REST page objects are no longer treated as event feeds;
  - single-event `.ics` links are not suggested as feeds;
  - normal `Accept`/`Accept-Language` headers are sent;
  - robots.txt blocks are reported as such;
  - new `--unverified` flag.
- Decisions needed (see `docs/survey.md`): (1) how to handle the 403 pages (browser adapter vs. alternative source vs. unsupported); (2) whether public calendar feeds (Google Calendar iCal) may be fetched despite robots.txt.

Decisions applied (2026-10-07, §0.7–0.8):
- `unsupported` (no alternative source found): MIT Harris Physics Colloquium, Princeton Hamilton Colloquium, Princeton Astroparticle Seminar, Michigan HEP-Astro (group id unknown). ITC Luncheon is also unsupported and set to `active: false`, because CfA states the lunches are not being held.
- Alternative sources kept: Michigan Physics uses events.umich.edu group 3804, not the refused LSA page. Harvard Physics uses its public Google Calendar feed under the new robots exception.
- Unsupported series count as settled (`verified: true`). The remaining 6 unverified series are Caltech Physics/TAPIR (series ids), CIERA ×2, Harvard Physics and Michigan Physics. They will be settled by `talk-tracker probe --unverified`.

Re-probe of the remaining 6 (2026-10-07) closed M1:
- Harvard Physics: public Google Calendar OK (574 events). Michigan Physics: events.umich.edu group 3804 OK.
- CIERA Interdisciplinary: calendar 4336 answers with 0 upcoming events (check the archive in M2). CIERA Astrophysics Seminar moved to `html` on its program page.
- Caltech Physics and TAPIR: `html` on the shared listing; the series-level iCal feed awaits the series ids.
- Probe fix: unchecked overflow candidates no longer drive the suggestion when other candidates were checked.

Exit criterion met: every pilot series has a confirmed adapter or is `unsupported` with a reason.

Notes for M2:
- Adapters needed by the registry: `html` (20 series, the bulk of the work), `ical` (4), `indico` (2), `planitpurple` (2), `tribe` (1), `localist` (1). `rss` and `browser` are not needed for the pilot.
- `html` listings that mix several named series (UChicago A&A/KICP, IAS calendar, Caltech physics calendar, MKI) need a per-entry series-label filter.
- Fetching must use `talk_tracker.policy` (robots exception for public calendar feeds).

### M2 — adapters (2026-10-07; code complete, live capture pending)
Delivered:
- `fetch.py`: allowlist, robots.txt with the §0.8 exception, rate limit, retries, cache/record/replay stores. The probe now reuses it.
- Adapters: `ical` (icalendar + recurring-ical-events), `indico`, `localist` (department slug resolved to a filter id), `tribe`, `planitpurple`, and `html` (CSS selectors in `params`).
- Shared `include_pattern` / `exclude_pattern` filters for sources that mix series.
- `RawEvent.label` for per-entry series names.
- `scrape`, which writes a run log to `data/runs/` and can dump raw events as JSON Lines. Exit status 1 if any series errors.
- `capture`, which records fixtures; for `html` series without selectors it saves the listing pages.
- Tests: 128, on synthetic fictional fixtures, plus `tests/test_live_fixtures.py`, which replays captured fixtures.

Not done yet (needs the live capture):
- CSS selectors for the 20 `html` series (until then they report `not_configured`).
- Live fixtures for the 10 feed series. That is the M2 exit criterion ("all pilot series with feeds fetch successfully against fixtures").

Decisions/deviations:
- New dependencies: icalendar, recurring-ical-events, beautifulsoup4, python-dateutil. No httpx.
- `rss` and `browser` adapters are not implemented, because no pilot series needs them.
- Unconfigured and unsupported series are reported, not treated as errors.
- Fixtures under `tests/fixtures/live/` are public event listings (§0.4); they may contain group members' names as speakers, which is public information.

M2 live capture (run 2026-11-30 by a group member, window 2026-09-01..12-01):
- Feed series OK and committed as replay fixtures (5): LBNL RPM (8 events), Caltech Astronomy (7), Harvard Physics (14), Northwestern P&A (9) and Stanford Physics (8). The Stanford fixture was dropped because it is 16 MB (see below); re-capture it.
- **HTTP 403 during capture** on Indico export (Fermilab JETP, CPC) and events.umich.edu iCal (Michigan Physics, Astronomy). The same hosts answered the M1 probe. Cause not yet known (query parameters, client reputation or rate rules); to be diagnosed with curl from the capturing machine.
- Selectors written from the saved pages for 14 `html` series, with fixtures and replay tests. Pages that list only upcoming talks (UChicago ×3, Fermilab, KIPAC colloquium and tea talk) have no events in the capture window; the replay test also checks a wide window. 403 on the page itself: IAS/Princeton ×2 and Michigan cosmology (still `html` without selectors, so `not_configured`).
- Registry changes:
  - CIERA: the program page says "In Fall 2024, CIERA Colloquia replaced Astrophysics Seminar". The series `northwestern-ciera-astrophysics-seminar` is now the CIERA Colloquia (type colloquium; date = last day of the speaker's visit). `northwestern-ciera-interdisciplinary-colloquium` is inactive (empty calendar).
  - MIT MKI: the event-type page shows post dates, not event dates. Both MKI series now read `/events/`, filtered by category.
  - Stanford Physics: Localist's filter list has no departments, so the department id (37955139533382) is sent as `group_id`. That is unverified; events are still filtered client-side.
  - Caltech Physics/TAPIR: the listing defaults to a day view without event markup. Both moved to the calendar's iCal feed (by analogy with the astro site), unverified.
  - Berkeley Physics: the LiveWhale listing is rendered by JavaScript. Moved to the LiveWhale iCal feed of the Physics group, unverified.
- html adapter additions: per-field regex `patterns`, ISO date-time fields (`time@datetime`), `{year}`/`{month}` URL templates, `default_time`; timezone words (PT, US/Central) are ignored when parsing dates.
- Remaining for the M2 exit criterion: re-capture Fermilab ×2, Michigan ×2, Stanford, Caltech ×2 and Berkeley Physics after the 403 diagnosis.

### Move to Claude Code (2026-12-14)
- `ce6c8d4` pushed to `m2-adapters`. Added `CLAUDE.md` (rules from §0, workflow, registry and fixture conventions, open M2 items) and `.claude/settings.json` (shared permission rules). `.gitignore` excludes `.claude/settings.local.json` and `CLAUDE.local.md`.
- From now on `PLAN.md` in the repository is the only copy of the plan. The copy in the Claude project (`claude/talk-tracker-plan.md`) is a frozen snapshot.
- The roster for M3/M4 is exported from the "Group Members" doc to `private/group.txt`. `.gitignore` excludes `private/` as a whole, and `tests/test_no_people_data.py` checks that it stays ignored. The fictional rosters in `tests/fixtures/people/` stay tracked for the tests.

### M2 — re-capture (2026-12-14, Claude Code)
Re-captured 6 of the 8 series for 2026-09-01..12-01; fixtures for 24 series are now committed.
- **Fermilab JETP and CPC (Indico):** the HTTP 403 of 2026-11-30 did not recur from the Claude Code machine (13 and 7 events). The fetcher sends the same headers as the probe, and the only difference in the request is the `from`/`to`/`order` query, so the refusal was most likely tied to the capturing machine or a temporary block.
- **Caltech Physics Colloquium and TAPIR:** the whole-calendar feed works, but it is campus-wide (565 events, 1 MB) and titles read "Speaker: Title", so `include_pattern` matched nothing. The listing's series filter gives ids 286 (Physics Colloquium Series) and 250 (TAPIR Seminar Series); `…/seminar-calendar/ical?series=<id>` returns only that series (~80 KB). Filters dropped. 7 and 11 events.
- **Berkeley Physics (LiveWhale):** without dates the iCal feed lists only upcoming events (1 on 2026-12-14). LiveWhale's `/start_date/…/end_date/…` path segments return the requested window, so past events are retrievable (`keeps_past_events: true`). 9 colloquia.
- **Stanford Physics (Localist):** the department id sent as `group_id` is honoured (8 events against 2683 unfiltered in the window); the capture is one page.
- **Michigan Physics and Astronomy:** events.umich.edu now answers iCal, RSS and JSON requests with a Cloudflare "Just a moment…" challenge (HTTP 403). Under §0.7 this is a refusal and is not worked around.

Code:
- `ical` adapter: `ics_url` may contain `{start}` and `{end}` (window's first and last day, end inclusive); `probe` fills them with today −90/+180 days.

Michigan decision (2026-12-14, §0.7: another source, else `unsupported`): lsa.umich.edu serves the same challenge as events.umich.edu. A web search found no other source (no researchseminars.org, Indico or Google Calendar listing; the old LCTP host no longer resolves). Michigan Physics, Astronomy and Cosmology are now `unsupported`, joining HEP-Astro, so **Michigan has no working series** until the challenge is lifted; each entry's notes keep the URL to restore. Registry: `html` 16, `unsupported` 8, `ical` 5, `indico` 2, `planitpurple` 2, `localist` 1, `tribe` 1.

Princeton/IAS decision (2026-12-14, same rule): web.astro.princeton.edu and www.ias.edu (pages and the IAS iCal feeds) now serve the same Cloudflare challenge. No other source: the web search found only those sites, and researchseminars.org lists IAS high-energy-theory, maths and ML series but no astrophysics. The Joint IAS/PU Astrophysics Colloquium and the IAS Astrophysics calendar are now `unsupported`, so **Princeton/IAS has no working series** either.

**M2 complete (2026-12-14).** Registry: 35 series; 25 supported (`html` 14, `ical` 5, `indico` 2, `planitpurple` 2, `localist` 1, `tribe` 1), of which 24 are active and all 24 have live fixtures replayed by `tests/test_live_fixtures.py` (the inactive CIERA Interdisciplinary calendar is empty); 10 `unsupported`. Exit criterion met.

Notes for M3/M4:
- Two pilot institutions (Michigan, Princeton/IAS) now contribute nothing; recall at those venues will be zero until their challenges are lifted. Re-check them with `talk-tracker probe --series ID` from time to time, and consider replacing them in the pilot set (§6).
- The Cloudflare challenges appeared between the M1 probe (2026-10-07) and the 2026-11-30 capture; other campus sites may follow. `check` (M4) should report a challenge page as its own failure kind.

### M3 — archive + matching (complete 2026-12-14, Claude Code)
Delivered on `m3-archive-matching`:
- `parse.py`: speakers (name + affiliation) from the speaker field, or from the title when the field names nobody. Seven title shapes seen live (`Name: Title`, `… Colloquium with Name: …`, `Speaker: Name (Aff) – Title: …`, `Colloquium: Name: "…"`, `Colloquium: Prof. Name, Aff`, `… Seminar - Name (Aff)`, `Talk by Name`), several speakers per talk, and an optional per-series `params.speaker_pattern`. A candidate must look like a personal name (no stop, event, topic or institution words). Live fixtures: speakers for 207/217 events; the other 10 are placeholders (holidays, panels, "rescheduled").
- `archive.py`: `data/events/YYYY-MM.jsonl` (local month, sorted), upsert with `first_seen`/`last_seen`/`last_changed`; vanished events are kept; files are rewritten only when their text changes. `scrape` writes to it (`--archive-dir`, `--no-archive`).
- `match.py` and `talk-tracker match`: confidence levels and collisions as in §5.5 (details in the module docstring). The output names group members and is never committed.
- `roster.py`: reads the "Name variants seen in databases" section into `variants`; people in the variants and conflicts sections may be written without middle initials. The group's current roster did not parse before this (a conflict entry without the middle initial).
- `indico`: speakers from contributions for "meeting" events (`detail: contributions`, set for Fermilab Wine & Cheese, which had no speakers at all), and names in given-name order.
- Tests: 253 (from 159), all on fictional names.

Exit criterion met:
- Re-running scrape is idempotent: `tests/test_archive.py::test_rescrape_is_idempotent` archives all 24 live fixtures twice; 162 events, no duplicates, byte-identical files; a later date only advances `last_seen`.
- The matcher passes collision tests on the fictional roster (`tests/test_match.py`): variants, accents, hyphens, initials, database order, same surname, initials inside a longer name, `not:` collisions.

Decisions and deviations:
- Event model (§4.3 amended): `speakers` list instead of `speaker_name`/`speaker_affiliation` (multi-speaker talks are common); event id from the source uid plus date when available, so "TBA" → real title is an edit, not a new event (the date is included because recurring iCal events share a UID); `first_seen`/`last_seen` as dates for same-day idempotency (git history of `data/` keeps the detailed edit record).
- Matching: the surname alone counts only as a parsed speaker's surname (low), never in title/abstract text, to keep the review list short. A `not:` entry that is just the person's own initials form is an ordinary collision (low unless the affiliation is plausible); only a distinct full name blocks a match.
- Plausible affiliations: Fermilab/FNAL, UChicago/KICP, Northwestern/CIERA, plus the person's roster institution (`match.DEFAULT_AFFILIATIONS`).

Checked against the real roster in the session (not committed; counts only):
- The archive built from the live fixtures (Sep–Nov 2026, 162 events) has **no** matches of any confidence. Plausible for three months at these venues, and consistent with §11.2: the known September talks were at non-pilot venues.
- Each roster person run through synthetic events (speaker field, title only, database order, initials + Fermilab, abstract mention): all 130 cases at the expected confidence, no cross-matches. This check found and fixed three gaps (database order with a leading initial, initials-form collisions, middle initial "A." read as the article).

Notes for M4:
- The repository's archive is still empty. The first live scrape and the 12-month backfill fill it; `keeps_past_events` and the date-window URLs (Berkeley, Indico, Localist) make backfill possible for most series.
- Recall can only be measured on known talks at the 8 working pilot institutions; with Michigan and Princeton/IAS unsupported, the validation sample may be very small (§11.2).
- `check` should flag Cloudflare challenge pages as their own failure kind (§12 M2 notes).
