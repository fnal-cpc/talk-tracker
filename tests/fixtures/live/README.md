# Live fixtures

Recorded responses for the series in `registry/`, produced on a machine with normal network
access:

```sh
talk-tracker capture --from 2026-09-01 --to 2026-12-01      # all series, or --series ID
```

Each `<series_id>/` directory holds `index.json` (URL → file), the response bodies, and
`window.json` (capture window and event count). `tests/test_live_fixtures.py` replays each
directory offline and checks that the adapter still yields the same number of events.

These are public event listings (§0.4). Re-capture a series whenever its registry entry or
adapter changes in a way that alters the request URLs.
