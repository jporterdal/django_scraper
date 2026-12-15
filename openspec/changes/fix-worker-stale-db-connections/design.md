## Context

See proposal.md (Why) for the incident. Relevant current state:

- The worker is `python manage.py run_huey` with `"workers": 2, "worker_type": "thread"`. Django database connections are per-thread, so each consumer thread has its own connection.
- `DATABASES` comes from `DATABASE_URL` via `env.db_url` with no `CONN_MAX_AGE` override, so the default of 0 applies. With `CONN_MAX_AGE=0`, Django is designed to close the connection at the end of each request. That cleanup is driven by `close_old_connections()`, which is connected to `request_started` / `request_finished`. A Huey consumer never sends those signals.
- `huey.contrib.djhuey` (huey 3.1.1) provides `close_db`, plus `db_task` / `db_periodic_task`, which wrap a task in it. `close_db` calls `close_old_connections()` before and after the task, and does nothing when `HUEY.immediate` is true. The bare `task` / `periodic_task` are just `HUEY.task` / `HUEY.periodic_task`, with no database handling.

## Goals / Non-Goals

**Goals:**

- A connection the database dropped never lasts past the task run that finds it broken.
- No change in immediate mode, so dev and the test suite behave the same.
- A test that fails if a future task is added with a bare decorator.

**Non-Goals:**

- Making a single in-flight run survive a connection loss. A `fetch_one` run that loses its connection partway through will still fail. Its fallback `terminalize` call uses the same dead connection, so it can fail too, and that run's `WebUpdate` can stay open. This failure mode already existed. It is limited to the runs in progress at the moment of the drop, and the incident was not this.
- Connection pooling or persistent connections for the worker.
- Alerting when the worker keeps failing.

## Decisions

### D1: Use djhuey's `db_task` / `db_periodic_task` on every task

Change only the decorators. The task bodies stay the same.

Alternatives considered:

- **Global `pre_execute` / `post_execute` hooks calling `close_old_connections()`.** These would automatically cover tasks added later. They are rejected because they repeat what djhuey already ships, and they would also need their own immediate-mode guard to match `close_db`. The regression test in D3 covers future tasks instead.
- **`CONN_HEALTH_CHECKS=True` on its own.** Django runs the health check only once per "request cycle", and that cycle is reset by `close_old_connections()`. Without that call in the worker, the check would run once per thread and never again. It would not have prevented the incident.
- **Catching `OperationalError` and retrying inside tasks.** This spreads connection handling through business code. It also does nothing for the periodic tasks, which would fail again the next minute on the same dead connection.
- **Relying on Railway's restart policy.** The process never exited, so there was nothing for the policy to restart.

### D2: Keep `CONN_MAX_AGE` at 0

With an age of 0, the `close_old_connections()` call after each run closes the connection, and the next run opens a new one. That costs one Postgres connection per task run. With two periodic tasks a minute plus the fan-out units, that is trivial here, and it means nothing long-lived is left to go stale. A later change could raise `CONN_MAX_AGE` and turn on `CONN_HEALTH_CHECKS` if connection setup ever shows up as a cost. `close_db` already handles expiry and broken connections in that setup too.

### D3: Regression tests in `test_background.py`

Two tests in a new `WorkerConnectionHygieneTests` class:

1. **Structural.** Find every `huey.api.TaskWrapper` in `tracking.tasks`, and assert that its `func.__wrapped__` is its `call_local`. `db_task` / `db_periodic_task` both set `call_local` to the original function and wrap it in `close_db` (which uses `functools.wraps`). A bare decorator sets neither, so any new task added with `@task` or `@periodic_task` fails this test.
2. **Behavioural.** Run both periodic tasks' wrapped `func` with `HUEY._immediate` patched to `False` and `huey.contrib.djhuey.close_old_connections` mocked. Assert two calls per run (one before, one after). The test patches the private `_immediate` attribute rather than the public `immediate` setter. The setter rebuilds Huey's storage for the non-immediate backend, which would mean Redis, and tests must not touch Redis.

Both tests were confirmed to fail against the old decorators.

## Risks / Trade-offs

- [A run in progress when the connection drops still fails, and a `fetch_one` unit may not terminalize (see Non-Goals).] → The damage is limited to that one run. The next schedule check starts a new `WebUpdate` normally. Making the unit's fallback `terminalize` reconnect is a separate change if it is ever needed.
- [`close_db` does nothing in immediate mode, so dev and tests never exercise real connection recycling.] → The behavioural test simulates non-immediate mode. Production is the only non-immediate environment.
- [D3's structural test depends on huey internals (`TaskWrapper.func`, `call_local`, `close_db` using `functools.wraps`).] → Huey is pinned in `requirements.txt`. If an upgrade changes these internals, the test fails loudly rather than passing by mistake.

## Migration Plan

1. Restart the Railway worker service to clear the current stuck state. This works with or without the fix deployed.
2. Deploy. Task names are unchanged, so tasks already queued in Redis still run.
3. Check the worker logs. The two periodic tasks should run every minute with no `OperationalError`, and items should lose the `stale` tag after their next scheduled update.

Rollback: revert the commit. There is no schema or data change.
