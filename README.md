# django_scraper

Web server for gently scraping search results and accumulating price data over time.

## Prerequisites

- Python 3.12+ (match your local venv)
- A virtual environment

## Setup

```bash
python -m venv venv
source venv/bin/activate
cd django_scraper
cp .env_sample .env   # edit SECRET_KEY and other values
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open http://localhost:8000/ — you will be redirected to log in. Use the superuser account you created. Configure sources and item-source links in the UI or Django admin.

## Running tests

```bash
source venv/bin/activate
cd django_scraper
python manage.py test tracking --settings=django_scraper.settings_test
```

Tests run offline with no Redis, Postgres, or live HTTP. The dedicated test settings module (`django_scraper/settings_test.py`) forces an in-memory SQLite database, synchronous (immediate) Huey tasks, and a fast password hasher, independent of `.env`.

To measure test coverage (configured via `.coveragerc`):

```bash
coverage run manage.py test tracking --settings=django_scraper.settings_test
coverage report -m
```

## Background updates

Manual “Update All Active” / “Update Selected” runs fan out one background task per item-source (`dispatch_fan_out`/`fetch_one`) rather than one task per run, so a single rate-limited or slow source doesn't hold up the others. In development and during tests, Huey runs tasks **immediately** in-process (`HUEY["immediate"] = True` when `DEBUG` is on) — no separate worker is required.

For real queued/scheduled runs in production:

```bash
# Requires Redis (settings.REDIS_URL, e.g. redis://localhost:6379/0; unset/"")
python manage.py run_huey
```

Only a running `run_huey` consumer dispatches periodic schedules; the web process alone does not. With `DEBUG=False` (or `HUEY_IMMEDIATE=False`) and a live Redis, start `run_huey` alongside the web app.

**Schedules** (`/schedules/`): named recurring scrapes with preset frequencies (Hourly, Twice Daily, Daily) and an anchor time in **America/Halifax**. Optional tag scope limits a run to active items with that tag; no tag means all active items. The dispatcher wakes each minute and fires due schedules once per interval (no backfill of missed windows). Outcomes appear in Scrape History like manual updates.

## Item metadata enrichment

An item can optionally be enriched with external reference metadata (image, description, link) from a **metadata provider** — e.g. a Magic: the Gathering card's art and text pulled from Scryfall. This is separate from vendor price search (`Source`/`ItemSource`) and purely display-only: it never affects search-relevance filtering.

- **Registry**: providers are a pure code registry (`tracking/metadata_providers.py::PROVIDERS`), the same pattern as the parser registry (`tracking/parsers.py::sources`) — no database table, no per-deployment configuration. An item's `metadata_provider_key` selects a registered key (or blank, to disable enrichment).
- **Fetched state**: lives on a separate `ItemMetadata` row (one-to-one with the item) — `status` (`unfetched`/`pending`/`matched`/`needs_review`/`no_match`/`error`), `external_id`, an operator `pinned_external_id` override, and the provider's opaque `payload`.
- **Display contract**: every provider maps its raw `payload` to exactly three fields — `thumbnail_url`, `description`, `external_url` — via `to_display(payload)`, computed at render time. Generic templates (item detail page, item list thumbnail) render only these three fields; provider-specific data (e.g. mana cost, rarity) stays inert inside `payload`.
- **Refresh queue**: refresh requests are enqueued through the single shared entrypoint `tracking/metadata.py::request_metadata_refresh` and drained at a bounded rate (`tracking/tasks.py::drain_metadata_fetch_queue`, ~once/minute, small batch per wake) — independent of the vendor rate-limit/budget subsystem (`tracking/ratelimit/`), which paces a different problem (live vendor-reported quota).
- **Failure handling**: a failed fetch sets `status=error` with no automatic retry. Recovery is the "Retry metadata fetch" action on the item detail page, a `text` edit (if unpinned), or a provider change.

### Seeing fetches actually happen in dev

Setting a provider on an item only *enqueues* a `MetadataFetchRequest` — nothing drains that queue except the periodic `drain_metadata_fetch_queue` task, and (like `dispatch_scheduled_updates`/schedules — see "Background updates" above) that task only fires inside a live `python manage.py run_huey` consumer process. Running `runserver` alone (with no separate `run_huey` process) leaves every request sitting at `unfetched`/`pending` forever — no error, just silent inertness. The item detail page shows a warning in this situation.

Unlike schedules, though, the fix under the dev/test default is **not** "start `run_huey` alongside `runserver`" — `run_huey` genuinely requires **both** `HUEY_IMMEDIATE=False` **and** a reachable Redis (`REDIS_URL`) to start at all; it is not an either/or, and neither is optional. Under the dev/test default (`HUEY_IMMEDIATE=True`, i.e. `DEBUG=True`), `run_huey` refuses to boot (`ConfigurationError`) regardless of Redis — immediate mode only governs how an already-dispatched task executes (inline vs. queued), not whether the consumer's scheduler thread runs.

| `HUEY_IMMEDIATE` | `runserver` alone | `runserver` + `run_huey` |
|---|---|---|
| `True` (dev/test default) | Requests enqueue; nothing drains them | `run_huey` refuses to start at all |
| `False` (prod / explicit) | Same — stuck forever | Works, but requires a real `REDIS_URL` |

For dev-mode spot checks, use the management command instead — it calls the same drain logic directly, in-process, with no Redis and no second process:

```bash
python manage.py drain_metadata_queue
```

This is a one-off escape hatch, not a substitute for `run_huey` in production — it drains whatever is pending at the moment you run it and does not run on any cadence. A synchronous fallback wired directly into the UI actions (mirroring how "Update Selected" calls `dispatch_fan_out` inline for price updates) was considered and rejected for now: expected dev-mode testing is occasional spot checks, not a routine workflow, so a manual command invocation is proportionate, and it avoids reintroducing a foreground-blocking-request path into the item create/edit views.

### Adding a new provider

1. In `tracking/metadata_providers.py`, subclass `MetadataProvider` and implement:
   - `resolve(item) -> ResolutionResult` — search/match the item, returning `MATCHED` (single confident match), `NEEDS_REVIEW` (candidates), or `NO_MATCH`.
   - `to_display(payload) -> {thumbnail_url, description, external_url}` — a pure mapping from your provider's raw shape to the generic three-slot contract.
   - `fetch_by_id(external_id)` — fetch a known identifier directly (used for a pinned/manually-entered ID).
2. Register it in the `PROVIDERS` dict: `PROVIDERS = {"scryfall": ScryfallProvider, "your_key": YourProvider}`. The key immediately becomes a selectable choice on the item create/edit/bulk-add forms — no migration needed.
3. Send a descriptive `User-Agent` on any outbound requests, per your provider's API guidelines (see `ScryfallProvider` for the pattern).

### Deferred / future directions

Explicitly out of scope for the initial implementation, noted here for when the need actually arises:

- A periodic re-sweep re-fetching metadata for already-`matched` items (only creation/update/manual-retry populate the queue today).
- Bulk "refresh all" / "refresh errored" actions across many existing items.
- A second registered provider — only the registry seam is proven out so far; a real second provider may reveal the three-slot display contract needs widening.

## Bulk item editing

Operators can change fields across many existing items at once from `view_terms`: check any rows (active or inactive) and click **Bulk Edit Selected** to open a persistent workspace scoped to that selection.

- **Persistent workspace, not a one-shot form**: the working item selection is carried forward as hidden fields across every Apply, so an operator can make several unrelated edits (e.g. a priority change, then a tag change) to the same selection without re-selecting from `view_terms`. Return to the item list only via the explicit **Done** action. An individual item can be dropped from the working selection via its row's "Remove" action, without affecting the rest.
- **Every field defaults to "leave unchanged"** — a real sentinel distinct from that field's normal blank/false value — so a round that only sets `priority` leaves `active`, tags, the metadata provider, and expected product-line/category untouched on every affected item.
- **Editable fields**:
  - `priority` — plain overwrite.
  - `active` — tri-state (leave / activate / deactivate); not a checkbox, since a checkbox can't represent "leave unchanged" independent of `active`'s own true/false.
  - `tags` — one add/remove/unchanged control per `Tag` in the system (never a full replace). Each row shows "Active on X / Y items" whenever at least one selected item currently has that tag, where Y is the whole selection size (any selected item could have a tag).
  - `metadata_provider_key` — leave / set / clear. A changed value is applied through the same shared `request_metadata_refresh`/`sync_metadata_after_save` entrypoint used by single-item create/edit and bulk add (see "Item metadata enrichment" above), so the provider-change reset (stale payload/external_id cleared, status back to `unfetched`) and refresh-enqueue behavior is reused, not reimplemented, at bulk scale.
  - `expected_product_line` / `expected_category` — one add/remove/unchanged control per row, never a full replace. Rows are grouped by vendor (every `Source` configured on at least one selected item, no minimum-shared-item threshold), sourced from `ObservedCategoryValue` scoped to that vendor, plus a trailing "Manual entry" group for any `source: null` value already present on at least one selected item's stored `expected_product_line`/`expected_category`. Each row shows "Active on X / Y items" whenever at least one selected item currently has that exact stored value — Y is the vendor's own item count for a vendor-scoped row (only items with that vendor configured could ever have it), or the whole selection size for a "Manual entry" row. Add applies a vendor-scoped row's value only to items in the selection that have that vendor configured via `ItemSource`; a "Manual entry" row's add applies to every item in the selection regardless of vendor configuration. Remove strips the exact stored `(value, source)` pair, gated the same way as add. Values are merged into or removed from each item's existing list, deduplicated by exact `(value, source)` pair equality — reapplying the same add or remove across rounds is a no-op, never a duplicate or an error. Authoring a **brand-new** manual value in bulk mode (one no selected item has yet) remains out of scope — see below.
  - **Search patterns** (`ItemSource.title_include_patterns`/`title_exclude_patterns`) — a "Search patterns" section grouped by `Source` (every `Source` configured on at least one selected item's `ItemSource`, no minimum-shared-item threshold, labeled by `Source.name` with its "N of M selected items configured" count). Each group holds an Include and an Exclude subsection, each offering one add/remove/unchanged control per pattern already configured on any selected item's `ItemSource` for that Source and field — an explicit "No patterns defined" note when none exist yet — plus a free-text textarea (one pattern per line, regex-validated) for adding brand-new patterns. Each pattern row shows "Active on X / Y items", where Y is the Source's own item count (only items with that Source's `ItemSource` configured could ever have the pattern). Add/remove apply only to items in the selection with that Source's `ItemSource` configured; items without it are unaffected and no `ItemSource` is created as a side effect. Unlike `expected_product_line`/`expected_category`, the free-text add path here is **not** deferred: search patterns have no `ObservedCategoryValue`-style suggestion fallback to draw rows from, so without free text a Source with no prior patterns anywhere in the selection could never get its first pattern added in bulk. An invalid regex line is reported back per `(source, field)` textarea without applying any line from that field; a pattern already present is a no-op, never a duplicate.
- **Best-effort per item**: an Apply round attempts every item in the working selection independently; one item's failure (e.g. a save error) does not stop the round from applying to the rest, and each item's outcome is reported individually.

### Deferred / future directions

- **Multi-user/concurrent modification is not detected or handled.** If an item in the working selection is deleted or otherwise modified by another user or process between being selected and a later Apply round in the same session, the round proceeds using the ordinary per-item save path with no bulk-edit-specific conflict detection — mirroring how "Item metadata enrichment" above documents its own deferred scope. Multi-user interaction is a broader, unaddressed concern for this single-operator tool today.
- Authoring brand-new `expected_product_line`/`expected_category` manual values via free text in bulk mode — the tri-state control only ever offers manual values *already present* somewhere in the selection; there's no bulk equivalent yet of the single-item edit form's manual textarea for typing a value no selected item has. This deferral does **not** extend to Search patterns above — that field's free-text add path is deliberately in scope, since patterns have no suggestion fallback the way `expected_*` does.
- An audit/undo log of bulk changes — a mistaken Apply (e.g. the wrong tag added to 50 items) has no built-in recovery path beyond manually reversing it.

## Editing one item's patterns

To change the title patterns on one item's sources, open the item's Sources page and click **Edit Patterns**. The button appears once the item has at least one source. The page edits Include and Exclude patterns only; URL suffix and pinned URL stay on each source's own **Edit** form.

- **Per-source groups**: each linked source has one add/remove/unchanged control per stored pattern, plus a box for new patterns, one per line. Patterns are stored exactly as typed, each as its own entry. Adding a pattern a source already has, or removing one it doesn't have, does nothing.
- **All sources group**: with two or more sources, a group at the top adds typed patterns to every source. It also has a row per distinct pattern, showing "On X / Y sources", to add or remove that pattern everywhere. If a row here conflicts with a source's own row, an explicit add wins for that source.
- **Apply and Done**: **Apply** saves and returns to the same page, so you can keep refining. **Done** returns to the Sources page. A round is all-or-nothing: one invalid line saves nothing, reports the error beside its box, and keeps your other entries.
- **Require all**: by default a title passes if it matches any Include pattern, so `5070` and `16\s?GB` together still keep a "GeForce RTX 4060 16GB". With **Require all Include patterns** ticked, a title must match every one. Excludes are unaffected. Put either/or alternatives on one line, such as `Foil|Etched`, because separate rows all become required, including rows from before you turned the setting on. Each source has its own checkbox, and the All sources group has a leave unchanged / require all / match any control that overrides those checkboxes for that round. The setting is also on the single-source Add and Edit forms and on Bulk Add, and the Sources page shows it in its **Include match** column as All or Any. Bulk Edit doesn't change it. A pattern added there to a source with Require all on must also match.
- **Match feedback**: each source shows how many of its distinct stored titles currently pass all relevance criteria, such as "12 of 15 stored titles match", with a warning at 0 because that source may contribute no price. This matters because results rejected at scrape time are never stored, so a too-strict pattern otherwise fails silently and can't be recovered. The count covers stored titles only, not titles rejected earlier or listed by the vendor now, so a source already narrowed by earlier patterns can show a flattering ratio.

In demo mode the page works on visitor-created items only. Patterns are limited to the presets, with no free-text boxes, and the Require all controls stay available.

## PostgreSQL

Database backend is selected by `DATABASE_URL`:

- **Unset** → SQLite file `db.sqlite3` (local dev and tests)
- **`DATABASE_URL=postgres://user:pass@host:5432/dbname`** → PostgreSQL

`psycopg` is already pinned in `requirements.txt`; it is used only when Postgres is configured. Migrations are backend-agnostic — apply them to an empty Postgres DB with `python manage.py migrate`.

To move existing SQLite data: `dumpdata` on SQLite (with `DATABASE_URL` unset), then `loaddata` on Postgres after migrate. Run `python manage.py sqlsequencereset tracking | python manage.py dbshell` on Postgres afterward so new integer PKs do not collide.

**Always run tests without `DATABASE_URL` set** so they stay on SQLite.

## Production deployment

The app is intended to run behind a reverse proxy that terminates TLS. Django serves the app via a WSGI server and serves its own collected static files (WhiteNoise); the proxy handles HTTPS.

The live deployment runs on Railway from the two Dockerfiles in this repo (`Dockerfile` for the app, `nginx/Dockerfile` for the proxy). See `docs/deployment_steps.md` for the services, settings and runbook. The rest of this section describes a generic, non-Docker host.

### Architecture

1. **Reverse proxy** (nginx or Caddy) — terminates TLS (e.g. Let's Encrypt) and `proxy_pass`es all requests, including `/static/`, to the WSGI server. Set `X-Forwarded-Proto: https` so Django detects HTTPS when `SECURE_DEPLOYMENT=True`.
2. **WSGI server** — run gunicorn or uvicorn against `django_scraper.wsgi:application`, e.g. `gunicorn django_scraper.wsgi:application --bind 127.0.0.1:8000`.
3. **Huey worker** — a separate process running `python manage.py run_huey` with Redis (`REDIS_URL`). The web process alone does not dispatch scheduled scrapes. See `docs/scheduling.md` for schedule behaviour.
4. **PostgreSQL** — set `DATABASE_URL` to a Postgres connection string. See `docs/postgres_migration.md` for migration from SQLite.
5. **Rate-limit awareness** (optional) — API-profiled `Source` rows (`rate_limit_profile`) pace themselves against vendor quota; the same Redis as the Huey worker (`REDIS_URL`) is required for that pacing (and its idempotency locks) to be shared correctly across more than one worker. See `docs/rate_limiting.md`.

### Required production `.env`

| Variable | Example / notes |
|----------|-----------------|
| `DEBUG` | `False` |
| `SECRET_KEY` | Fresh random key — **distinct from dev** (see below) |
| `ALLOWED_HOSTS` | Your public domain, e.g. `tracker.example.com` |
| `SECURE_DEPLOYMENT` | `True` — enables SSL redirect, secure cookies, HSTS, and proxy SSL header |
| `CSRF_TRUSTED_ORIGINS` | `https://tracker.example.com` (comma-separated if multiple) |
| `DATABASE_URL` | `postgres://user:pass@host:5432/dbname` |
| `REDIS_URL` | Redis for Huey; unset/`""` means not configured. Example: `redis://localhost:6379/0` |
| `HUEY_IMMEDIATE` | `False` (default when `DEBUG=False`) so tasks queue to Redis |

Generate a new secret key:

```bash
python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"
```

Never commit `.env` or reuse a dev key in production.

### Deploy checklist

```bash
source venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput   # writes to staticfiles/; the app serves these
python manage.py createsuperuser           # first deploy only
python manage.py check --deploy            # run with SECURE_DEPLOYMENT=True in .env
```

Start services:

```bash
gunicorn django_scraper.wsgi:application --bind 127.0.0.1:8000
python manage.py run_huey                  # separate terminal/service; requires Redis
```

Configure nginx/Caddy to:

- Redirect HTTP → HTTPS
- Proxy all requests, including `/static/`, to the WSGI bind address with `X-Forwarded-Proto: https` (the proxy can still cache static responses)

Local dev and tests keep `SECURE_DEPLOYMENT=False` (default) so the test client and `runserver` are unaffected.

## Demo mode

Setting `DEMO_MODE=True` turns a deployment into a public, no-login demo suitable for linking from a CV or portfolio. It needs one web process and a local SQLite file: no Redis, no Postgres, no Huey worker, and no outbound network traffic. With `DEMO_MODE` unset (the default), nothing below applies.

What demo mode does:

- **Forces the settings a public demo needs**: `DEBUG` off, inline background tasks, `REDIS_URL` ignored, `DATABASE_URL` ignored in favour of `DEMO_DATABASE_PATH` (SQLite in WAL mode), zero scrape delay, signed-cookie sessions, and a 64 KiB request-size limit. `SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` and `SECURE_DEPLOYMENT` are still required, as usual.
- **No login**: every request runs as a fixed, non-staff `demo` user. `/admin/` and `/accounts/` return 404.
- **No outbound HTTP**: searches are served by `tracking/demo/replay.py` from local catalogues (`tracking/demo/data/`), rendered in each demo source's real vendor JSON shape and parsed by the real parsers. Metadata comes from a local-file provider. Building the real `Fetcher` raises, and a socket guard blocks any non-loopback connection.
- **Writes are denied by default**: only the URL names in `DEMO_ALLOWED_WRITE_URL_NAMES` (`tracking/demo/middleware.py`) accept POSTs. Sources and Schedules are preset and read-only, `pinned_url`/`url_suffix` can't be set, and title patterns can only be picked from `tracking/demo/data/patterns.json`.
- **Protected seed data**: five invented cards (fixed PKs in `tracking/demo/data/seed.json`) and their tags can't be edited or deleted. Visitors can still run price updates on them and create their own items alongside them.
- **Automatic reset**: the sandbox is restored to the seed state on boot (`python manage.py demo_reset`) and on the first request after the demo has been idle for at least `DEMO_RESET_IDLE_SECONDS` *and* at least `DEMO_RESET_MIN_INTERVAL_SECONDS` have passed since the last reset. Seed price history is regenerated to end at the moment of the reset.

Demo-only settings (each also readable from an environment variable of the same name; ignored unless `DEMO_MODE` is true):

| Setting | Default | Meaning |
|---|---|---|
| `DEMO_RESET_IDLE_SECONDS` | `3600` | Idle time required before a reset |
| `DEMO_RESET_MIN_INTERVAL_SECONDS` | `3600` | Minimum time between resets |
| `DEMO_ACTIVITY_WRITE_INTERVAL_SECONDS` | `60` | Activity is recorded at most this often, so a reset can lag the idle threshold by up to this much |
| `DEMO_SEED_HISTORY_DAYS` | `28` | Days of simulated daily price history for seed items |
| `DEMO_MAX_VISITOR_ITEMS` | `25` | Items visitors can create in total |
| `DEMO_MAX_VISITOR_TAGS` | `10` | Tags visitors can create in total |
| `DEMO_BULK_ADD_MAX_TERMS` | `10` | Bulk-add terms per submission |
| `DEMO_UPDATE_MIN_INTERVAL_SECONDS` | `30` | Minimum time between price update runs, demo-wide |
| `DEMO_MAX_SEARCH_RESULTS` | `20000` | Stored results at which updates pause until the next reset |
| `DEMO_DATABASE_PATH` | `BASE_DIR/demo.sqlite3` | SQLite file used in demo mode |

Run it locally:

```bash
DEMO_MODE=True SECRET_KEY=dev-only ALLOWED_HOSTS=localhost \
  sh -c "python manage.py migrate && python manage.py collectstatic --noinput && python manage.py demo_reset && gunicorn --bind 127.0.0.1:8000 django_scraper.wsgi"
```

To change the demo cards, edit `tracking/demo/data/` (`seed.json`, `metadata.json`, `catalogue/*.json`), then regenerate the card images with `python tracking/demo/make_thumbnails.py`. The generated SVGs are committed. See `docs/deployment_steps.md` for deploying the demo.

