## Why

On 2026-12-12 at 07:25 (America/Halifax), Postgres on the Railway deployment dropped the background worker's database connections. From then on, every run of the two once-a-minute tasks (`dispatch_scheduled_updates` and `drain_metadata_fetch_queue`) failed with `django.db.utils.OperationalError: the connection is closed`. No scheduled `WebUpdate` was created, so every item showed the `stale` tag. The worker process stayed up and kept failing, so Railway's restart policy never kicked in. It only recovered after a manual restart.

The cause is that all four Huey tasks in `tracking/tasks.py` used djhuey's bare `task` / `periodic_task` decorators. In the web process, Django recycles stale or broken connections at the start and end of each request. The worker has no request cycle, and the bare decorators do not run that cleanup. Each consumer thread therefore opened one connection and kept it for the life of the process, even after the database had closed it.

## What Changes

- All four tasks (`fetch_one`, `fetch_metadata`, `dispatch_scheduled_updates`, `drain_metadata_fetch_queue`) now use djhuey's `db_task` / `db_periodic_task`. These close stale, broken, or expired connections before and after each run. A connection the database dropped is replaced on the next task run instead of failing every run after it.
- The `tracking/tasks.py` module docstring records why every task must use the `db_` decorators.
- New regression tests check that every task in `tracking.tasks` is wrapped this way, and that the periodic tasks recycle connections when Huey is not in immediate mode.
- Not changed: immediate mode (dev and the test suite). The `db_` wrappers do nothing extra there, so manual updates under `runserver` behave exactly as before.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `container-deployment`: adds a requirement that the background worker started from the image recovers from dropped database connections on its own, without a restart. This spec already defines the worker (`python manage.py run_huey` from the same image), and it is the only capability that does.

## Impact

- **Code:** `tracking/tasks.py`: the decorator import, the four task decorators, and the docstring and comments that mention the decorators. Task bodies, signatures, and task names are unchanged, so messages already queued in Redis still resolve to the same tasks.
- **Tests:** `WorkerConnectionHygieneTests` in `tracking/tests/test_background.py`. The rest of the suite is unchanged and passes.
- **Settings / dependencies / migrations:** none. `CONN_MAX_AGE` stays at Django's default of 0, so each task run opens its own connection and closes it afterwards.
- **Operations:** deploying this does not repair a worker that is already stuck. The live incident needs one manual restart of the worker service, either before the deploy or as part of it.
