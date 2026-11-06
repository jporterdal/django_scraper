# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this project is

A single-operator Django web app that gently scrapes vendor search results and accumulates price history over time. The operator defines items to track (search terms, in practice mostly Magic: the Gathering cards), links each one to vendor sources, and runs scrapes manually or on a schedule. The app then shows the latest lowest price across vendors, price-history charts, and optional display metadata such as card art.

"Gently" is a core requirement: requests are delayed and jittered, and API-backed sources pace themselves against the quota the vendor reports.

The real deployment runs on Railway (nginx, web, Huey worker, Postgres, Redis). See `docs/deployment_steps.md`. The same code can also run as a public, no-login portfolio demo (see [Demo mode](#demo-mode)).

## Commands

Run everything from the repo root with the venv active (`source venv/bin/activate`). First-time setup is in `README.md`.

```bash
# Full test suite (offline, about 15s). --settings is required.
python manage.py test tracking --settings=django_scraper.settings_test

# One module or class (append .test_name for a single test)
python manage.py test tracking.tests.test_matching --settings=django_scraper.settings_test
python manage.py test tracking.tests.test_matching.TermMatchesTests --settings=django_scraper.settings_test

# Coverage (configured in .coveragerc)
coverage run manage.py test tracking --settings=django_scraper.settings_test
coverage report -m

python manage.py runserver
python manage.py makemigrations tracking
python manage.py drain_metadata_queue   # one-off metadata drain for dev, no Redis needed
python manage.py run_huey               # worker; needs HUEY_IMMEDIATE=False AND a reachable REDIS_URL
python manage.py demo_reset             # refuses to run unless DEMO_MODE=True
openspec list                           # active OpenSpec changes and task progress
```

No linter or formatter is configured.

`settings_test` forces in-memory SQLite, immediate Huey, and `DEMO_MODE=False`, regardless of `.env`. Keep `DATABASE_URL` unset when running tests.

## Architecture

Everything lives in one app, `tracking/`. `search_scrape/` is a small standalone library that provides the HTML `SearchParser` base class.

### Domain model (`tracking/models.py`)

- `SearchableItem`: a thing to track. Holds the search term (`text`) and per-vendor `expected_product_line` / `expected_category` values.
- `Source`: a vendor. Selects a parser, an HTTP method, and a `rate_limit_profile`.
- `ItemSource`: the item × source link, and **the unit of scrape work**. Holds title include/exclude regex patterns and an optional `pinned_url`.
- `WebUpdate`: one scrape run. `FetchJob`: the terminal outcome of one unit in a run. `SearchResult`: one stored vendor listing.
- `UpdateSchedule`: a recurring run. Times are in America/Halifax, which is also the project `TIME_ZONE`.
- `ItemMetadata` / `MetadataFetchRequest`: display-only enrichment and its queue. Never affects relevance filtering.

### Scrape pipeline

1. `tasks.dispatch_fan_out` creates the `WebUpdate` and enqueues one `fetch_one` Huey task per `ItemSource`. Manual updates and schedules both go through it, so a slow or rate-limited vendor doesn't hold up the others.
2. `fetch_one` is idempotent, guarded by `locks.py` and existing `FetchJob` rows. It calls `scrape.fetch_one_unit`, which fetches (`fetcher.py`), parses (`parsers.py`, registered in the `sources` dict), and stores results.
3. Each unit either terminalizes or, when the pacer in `ratelimit/` defers it, requeues itself. `WebUpdate` closes only when every unit has terminalized, so **every code path in a unit must end in `scrape.terminalize`**, including unexpected errors. Otherwise the run never finishes.

`scrape.run_web_update` is a synchronous driver for tests and `SearchResult.update_from_web`. Production doesn't use it, but it calls the same `fetch_one_unit`.

### Relevance is checked twice

Results are filtered at ingest by the parsers, and **re-validated at read time** against the item's *current* criteria (`matching.result_matches_item_source`). Editing a term, pattern, or expected value retroactively changes which stored rows feed Latest price and the chart.

This never deletes or mutates stored rows: excluded rows stay in the detail-page table and in exports. Any new price calculation must apply the read-time check too. See `openspec/specs/retroactive-result-matching/spec.md`.

### Background tasks and Huey modes

`HUEY["immediate"]` defaults to `DEBUG`. In immediate mode, dispatched tasks run inline, which makes manual updates work under plain `runserver`.

Periodic tasks (`dispatch_scheduled_updates`, `drain_metadata_fetch_queue`) only fire inside a live `run_huey` consumer. In dev, schedules and metadata fetches therefore sit idle with no error. `run_huey` won't start in immediate mode, so use `drain_metadata_queue` for metadata spot checks.

Rate-limit budgets and unit locks use Redis when `REDIS_URL` is set and an in-memory store otherwise. The in-memory store is not correct for more than one worker.

### Registries

Parsers (`parsers.py::sources`) and metadata providers (`metadata_providers.py::PROVIDERS`) are plain code dicts with no database table. `README.md` describes how to add a provider. Providers map their raw payload to exactly three display fields through `to_display`.

### Demo mode

`DEMO_MODE=True` (`tracking/demo/`, plus the `if DEMO_MODE:` block in `django_scraper/settings.py`) makes the app a public sandbox that needs no Redis, Postgres, or network access. Changes outside `tracking/demo/` can still affect it:

- **POSTs are denied by default.** A new write view only works in the demo if its URL name is added to `DEMO_ALLOWED_WRITE_URL_NAMES` in `tracking/demo/middleware.py`.
- `Fetcher.from_settings()` returns `ReplayFetcher`, which renders local catalogues in real vendor JSON shapes for the real parsers. Always build fetchers through `from_settings`; constructing `Fetcher` directly raises in demo mode. A socket guard blocks any non-loopback connection.
- Demo middleware is always installed and does nothing unless `DEMO_MODE` is on. Demo tests opt in with `override_settings(DEMO_MODE=True)`; see `tests/demo_base.py`.
- After editing demo cards in `tracking/demo/data/`, regenerate the committed SVGs with `python tracking/demo/make_thumbnails.py`.

## Conventions

These come from `spec/agentrules.md`. Rules 0, 9, and 10 in that file cover the older `plan.md` workflow; read them if you're assigned a section of a plan file.

- **Don't stage or commit without an explicit request from the user.** Edits get reviewed locally first. For now, don't offer to stage or commit either.
- **Tests make no network or service calls:** no Redis, no Postgres, no live HTTP. Mock fetchers and use fixtures under `tracking/fixtures/`.
- **Test location:** `tracking/tests/test_<topic>.py`, extending the relevant topic module where one exists. Shared helpers are in `tests/base.py` and `tests/factories.py`.
- **The full suite must pass** before a step counts as done.
- **Dependencies** are pinned in `requirements.txt` and also installed into the venv. Don't invent versions.
- **Migrations:** run `makemigrations tracking` when models change, chained off the current head. The app is deployed, so call out any data backfill needed when a schema change makes old rows meaningless (precedent: `0019_backfill_observed_category_values`).
- **Parser result contract:** `{"title": str, "price": float, "category": str, "instock": 0|1}`, plus `product_line` from `JSONSearchParser.add_result`. Out-of-stock storage as `price=None` belongs in `scrape.py`, not in parsers.
- **No vendor hosts or names in application code.** Name parsers after the platform (`ShopifyParser`, `storepass`).

## Spec-driven workflow (OpenSpec)

Non-trivial work goes through OpenSpec, using the `/opsx:*` commands (`explore`, `propose`, `apply`, `update`, `sync`, `archive`):

- `openspec/changes/<name>/`: active changes (`proposal.md`, `design.md`, `specs/`, `tasks.md`).
- `openspec/specs/`: the current source-of-truth requirements, by capability. Check here for intended behaviour.
- `openspec/changes/archive/<date>-<name>/`: completed changes.

The usual sequence is: commit the change artifacts, commit the implementation, then archive. Work reaches `main` through GitHub PRs, from `dev` or from feature branches named after the change.

Code comments often cite decisions like `D8` or `task 4.2`. Those refer to the `design.md` and `tasks.md` of the change that introduced the code, which is usually in the archive by now.

## Commit messages

These apply when the user has asked for a commit.

**Never add a `Co-Authored-By` line or any other attribution to a commit message.** This overrides Claude Code's default.

**OpenSpec commits are a subject line only, with no body:**

| When | Format | Example |
|---|---|---|
| Change artifacts created | `opsx change <change-name>` | `opsx change dockerize-railway-deploy` |
| Artifacts revised mid-change (uncommon) | `opsx doc update: <what changed>` | `opsx doc update: planning mgmt command for updating metadata in dev` |
| Change archived | `opsx archive <change-name>` | `opsx archive dockerize-railway-deploy` |

`<change-name>` is the exact directory name under `openspec/changes/`.

**Implementation commits** use one of three prefixes: `feat: <summary>`, `fix: <summary>`, or `chore: <summary>`.

Agent-written implementation commits may include a body. Keep it brief, and only add summary information that the diff doesn't already show.
