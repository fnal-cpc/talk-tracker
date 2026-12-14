# M1 pilot survey

Date: 2026-10-07.

**Method.** The first pass used web search and text extraction of the series pages
(Princeton and MIT pages were supplied by the group). It was done from a sandbox that could
not reach the sites. A group member then ran `talk-tracker probe` from a normal network on
2026-10-07, and the results were applied to the registry. A series is `verified: true` when
the probe reached its configured source: the feed returned events, or, for `html`, the
listing page loaded and no better feed was found. Remaining TBD ids are in each series'
`notes`.

To re-check series later (e.g. after editing the registry), run:

```sh
talk-tracker probe --unverified --json probe-results.json > probe-results.md
```

## Summary (final, after re-probe on 2026-10-07)

* 10 institutions, 35 series: 20 colloquium, 13 seminar, 2 other (KIPAC tea talk,
  ITC luncheon; not counted as invited by default). 34 are active; the ITC luncheon is
  suspended.
* **All 35 settled:** 30 have a confirmed source and 5 are `unsupported`.
  * Structured feeds (9):
    * Indico ×2: Fermilab JETP (241 events) and CPC (55).
    * iCal ×4: Harvard Physics public Google Calendar (574 events), Caltech Astronomy
      series feed (36), Michigan Physics (4) and Michigan Astronomy (5).
    * PlanIt Purple ×2: Northwestern P&A (7 upcoming) and CIERA Interdisciplinary
      (0 upcoming; check the archive in M2).
    * Localist ×1: Stanford Physics.
    * The Events Calendar ×1: LBNL RPM.
  * `html` (20): the listing page loads and no series-level feed exists. The CIERA
    Astrophysics Seminar moved here from `planitpurple`, because no calendar is linked and
    the program page lists the talks.
  * `unsupported` (5): MIT Physics, Princeton Hamilton, Princeton Astroparticle, Michigan
    HEP-Astro, ITC Luncheon.
* Adapters: `html` 20, `unsupported` 5, `ical` 4, `indico` 2, `planitpurple` 2, `tribe` 1,
  `localist` 1.
* Past events: 33 series appear to keep past events; 2 unknown (Berkeley Physics, CfA).
* Platforms confirmed by the probe:
  * WordPress: Fermilab (no events API), LBNL RPM (The Events Calendar), MIT MKI (no events
    plugin), CIERA.
  * Drupal 10/11: KIPAC, SLAC, IAS, Princeton Astro, CfA.
  * Other platforms: LiveWhale (events.berkeley.edu), Open Berkeley, Localist
    (events.stanford.edu), PlanIt Purple, Happening @ Michigan, Indico (Fermilab, LBNL),
    the Caltech calendar CMS (series iCal feed `/calendar/ical?series=<id>`), Google
    Calendar, and unbranded or static pages (UChicago, Berkeley cosmology, Michigan LITP).

## Decisions (2026-10-07)

1. **HTTP 403 for automated clients** (PLAN.md §0.7). Where another source exists for the
   same series, it is used: Michigan Physics uses events.umich.edu. Otherwise the series is
   `unsupported`: MIT Physics, Princeton Hamilton Colloquium, Princeton Astroparticle,
   Michigan HEP-Astro. The ITC Luncheon is unsupported and inactive, because the CfA says the
   lunches are not being held.
2. **robots.txt exception for public calendar feeds** (PLAN.md §0.8; `talk_tracker.policy`).
   Google Calendar public iCal and Outlook published-calendar URLs are fetched despite
   robots.txt. Harvard Physics therefore uses its public Google Calendar.
3. Per-event iCal links are not feeds. The Caltech physics pages offer only these, so the
   probe ignores one-event files when it suggests an adapter.

## Gaps and open items

| Item | Status |
|---|---|
| Caltech Physics Colloquium, TAPIR seminar | Resolved 2026-12-14: `ical?series=286` and `ical?series=250` (ids from the listing's series filter). |
| CIERA Interdisciplinary Colloquia | Calendar 4336 has no upcoming events. Check `archive=1` in M2; mark inactive if empty. |
| CIERA Astrophysics Seminar | `html` on the program page; switch to `planitpurple` if a calendar id turns up. |
| Michigan HEP-Astro seminar | Unsupported. Since 2026-12-14 all umich.edu sources answer with a Cloudflare challenge, so the group id would not help. |
| Michigan cosmology seminar | Unsupported 2026-12-14 (Cloudflare challenge on lsa.umich.edu and events.umich.edu). |
| Berkeley Physics Colloquium | Resolved 2026-12-14: LiveWhale Physics group iCal with `/start_date/{start}/end_date/{end}`, filtered to colloquia. |
| KIPAC (3 series) | Drupal pages reference Localist. Check for a KIPAC group on events.stanford.edu (structured data). |
| IAS astrophysics iCal feeds | Exist (`/ical/Astrophysics.ics`, …) but return 403. Since 2026-12-14 the pages do too (Cloudflare); both IAS/Princeton astro series are unsupported. |
| Stanford Physics Colloquium | Resolved 2026-12-14: the department id sent as `group_id` is honoured by Localist. |
| MIT MKI Science Talks | Event-type slug TBD. |
| Harvard Astronomy department colloquium | Not identified separately from the CfA Colloquium. |

## M2 changes (2026-11-30)

See PLAN.md §12 (M2 live capture): CIERA Colloquia replaced the Astrophysics Seminar in
Fall 2024; CIERA Interdisciplinary is inactive; MKI series read `/events/`; Caltech Physics,
TAPIR and Berkeley Physics moved to iCal feeds that still need to be verified.

## M2 changes (2026-12-14)

See PLAN.md §12 (M2 re-capture): Fermilab Indico answers again; Caltech Physics and TAPIR
use per-series iCal feeds; Berkeley Physics requests an explicit date window (without it
the LiveWhale feed lists only upcoming events); Stanford's `group_id` is honoured;
events.umich.edu now answers every automated request with a Cloudflare challenge.

Michigan (decided 2026-12-14, PLAN.md §0.7): events.umich.edu and lsa.umich.edu serve the
challenge for feeds and pages alike. A web search found no other source (no
researchseminars.org, Indico or Google Calendar listing; the old LCTP host no longer
resolves), so Michigan Physics, Astronomy and Cosmology are now `unsupported`, like
HEP-Astro. Michigan has no working series until the challenge is lifted; the notes keep
the feed URLs to restore.

Registry after these changes: 35 series, all verified; adapters `html` 16, `unsupported` 8,
`ical` 5, `indico` 2, `planitpurple` 2, `localist` 1, `tribe` 1. Past events: 34 series
keep them; 1 unknown (CfA).

Princeton/IAS (decided 2026-12-14, same rule): web.astro.princeton.edu and www.ias.edu
(pages and iCal feeds) now serve the Cloudflare challenge too, and no other source exists
(researchseminars.org lists no IAS or Princeton astrophysics series). The Joint IAS/PU
Astrophysics Colloquium and the IAS Astrophysics calendar are `unsupported`.

Registry at the end of M2: 35 series; adapters `html` 14, `unsupported` 10, `ical` 5,
`indico` 2, `planitpurple` 2, `localist` 1, `tribe` 1.

## Registry

Generated with `talk-tracker list`:

| series | institution | type | adapter | verified | keeps past | url |
|---|---|---|---|---|---|---|
| berkeley-physics-colloquium | UC Berkeley / Lawrence Berkeley National Laboratory | colloquium | ical | yes | true | https://events.berkeley.edu/physics/all/search/Colloquia |
| berkeley-astronomy-colloquium | UC Berkeley / Lawrence Berkeley National Laboratory | colloquium | html | yes | true | https://astro.berkeley.edu/astronomy-colloquium |
| berkeley-cosmology-seminar | UC Berkeley / Lawrence Berkeley National Laboratory | seminar | html | yes | true | https://cosmology.lbl.gov/sem_bcg_future.html |
| berkeley-lbnl-rpm | UC Berkeley / Lawrence Berkeley National Laboratory | seminar | tribe | yes | true | https://rpm.physics.lbl.gov/ |
| caltech-physics-colloquium | California Institute of Technology | colloquium | ical | yes | true | https://physics.caltech.edu/events/seminar-calendar |
| caltech-astronomy-colloquium | California Institute of Technology | colloquium | ical | yes | true | https://www.astro.caltech.edu/calendar/filter?date_start=&date_end=&type=all&search=&past=0&mc=1&series=22 |
| caltech-tapir-seminar | California Institute of Technology | seminar | ical | yes | true | https://physics.caltech.edu/events/seminar-calendar |
| fnal-colloquium | Fermi National Accelerator Laboratory | colloquium | html | yes | true | https://events.fnal.gov/colloquium/ |
| fnal-jetp-seminar | Fermi National Accelerator Laboratory | seminar | indico | yes | true | https://theory.fnal.gov/jetp/ |
| fnal-cpc-seminar | Fermi National Accelerator Laboratory | seminar | indico | yes | true | https://astro.fnal.gov/events/seminars/ |
| harvard-physics-colloquium | Harvard University / Center for Astrophysics | colloquium | ical | yes | true | https://www.physics.harvard.edu/colloq |
| harvard-cfa-colloquium | Harvard University / Center for Astrophysics | colloquium | html | yes | unknown | https://www.cfa.harvard.edu/node/9159 |
| harvard-itc-luncheon | Harvard University / Center for Astrophysics | other | unsupported | yes | true | https://itc.cfa.harvard.edu/luncheons |
| mit-physics-colloquium | Massachusetts Institute of Technology | colloquium | unsupported | yes | true | https://physics.mit.edu/events/david-and-edith-harris-physics-colloquium-series/ |
| mit-mki-astrophysics-colloquium | Massachusetts Institute of Technology | colloquium | html | yes | true | https://www.space.mit.edu/events/event-type/astrophysics-colloquium/ |
| mit-mki-science-talks | Massachusetts Institute of Technology | seminar | html | yes | true | https://www.space.mit.edu/events/ |
| northwestern-physics-astronomy-colloquium | Northwestern University | colloquium | planitpurple | yes | true | https://planitpurple.northwestern.edu/calendar/3758 |
| northwestern-ciera-interdisciplinary-colloquium | Northwestern University | colloquium | planitpurple | yes | true | https://ciera.northwestern.edu/programs/interdisciplinary-colloquia/ |
| northwestern-ciera-astrophysics-seminar | Northwestern University | colloquium | html | yes | true | https://ciera.northwestern.edu/programs/astrophysics-seminars |
| princeton-ias-joint-astrophysics-colloquium | Princeton University / Institute for Advanced Study | colloquium | unsupported | yes | true | https://web.astro.princeton.edu/events/colloquia |
| princeton-ias-astrophysics-seminars | Princeton University / Institute for Advanced Study | seminar | unsupported | yes | true | https://www.ias.edu/sns/events/astrophysics |
| princeton-physics-colloquium | Princeton University / Institute for Advanced Study | colloquium | unsupported | yes | true | https://phy.princeton.edu/events/donald-r-hamilton-colloquium-series |
| princeton-astroparticle-seminar | Princeton University / Institute for Advanced Study | seminar | unsupported | yes | true | https://phy.princeton.edu/events |
| stanford-physics-colloquium | Stanford University / SLAC / KIPAC | colloquium | localist | yes | true | https://events.stanford.edu/department/applied_physicsphysics_colloquium |
| stanford-kipac-astrophysics-colloquium | Stanford University / SLAC / KIPAC | colloquium | html | yes | true | https://kipac.stanford.edu/events/astrophysics-colloquium-0 |
| stanford-kipac-seminar | Stanford University / SLAC / KIPAC | seminar | html | yes | true | https://kipac.stanford.edu/events/kipac-seminar-0 |
| stanford-kipac-tea-talk | Stanford University / SLAC / KIPAC | other | html | yes | true | https://kipac.stanford.edu/events/kipac-tea-talk-0 |
| stanford-slac-colloquium | Stanford University / SLAC / KIPAC | colloquium | html | yes | true | https://colloquium.slac.stanford.edu/upcoming-events |
| uchicago-physics-colloquium | University of Chicago | colloquium | html | yes | true | https://physics.uchicago.edu/events/category/colloquia-and-lectures/ |
| uchicago-astro-colloquia | University of Chicago | colloquium | html | yes | true | https://astrophysics.uchicago.edu/events/category/colloquia/ |
| uchicago-astro-seminars | University of Chicago | seminar | html | yes | true | https://astrophysics.uchicago.edu/events/category/seminars |
| umich-physics-colloquium | University of Michigan | colloquium | unsupported | yes | true | https://lsa.umich.edu/physics/news-events/seminars-colloquia/department-colloquia.html |
| umich-astronomy-colloquium | University of Michigan | colloquium | unsupported | yes | true | https://lsa.umich.edu/physics/news-events/seminars-colloquia/astronomy-colloquia.html |
| umich-hep-astro-seminar | University of Michigan | seminar | unsupported | yes | true | https://lsa.umich.edu/physics/news-events/seminars-colloquia/hep-astro-seminars.html |
| umich-cosmology-seminar | University of Michigan | seminar | unsupported | yes | true | https://lsa.umich.edu/litp/news-events/all-events/seminars/um-cosmology-group-seminars.html |
