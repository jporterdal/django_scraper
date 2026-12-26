## 1. Regression tests first

- [x] 1.1 In `tracking/tests/test_background.py`, add `WorkerConnectionHygieneTests` with the two tests from design.md D3. The structural test asserts that every `TaskWrapper` in `tracking.tasks` wraps `close_db`. The behavioural test asserts that `dispatch_scheduled_updates` and `drain_metadata_fetch_queue` call `close_old_connections` twice per run when `HUEY._immediate` is `False`. Verify: on the old decorators, `python manage.py test tracking.tests.test_background.WorkerConnectionHygieneTests --settings=django_scraper.settings_test` fails for all four tasks (structural) and both periodic tasks (behavioural).

## 2. Fix

- [x] 2.1 In `tracking/tasks.py`, import `db_periodic_task, db_task` from `huey.contrib.djhuey` in place of `periodic_task, task`. Switch `fetch_one` and `fetch_metadata` to `@db_task()`, and `dispatch_scheduled_updates` and `drain_metadata_fetch_queue` to `@db_periodic_task(crontab(minute="*"))`. Verify: `grep -nE "^@(task|periodic_task)" tracking/tasks.py` returns nothing, and the 1.1 tests pass.
- [x] 2.2 Explain in the `tracking/tasks.py` module docstring why every task must use the `db_` decorators, and update the two comments that said `@periodic_task` to `@db_periodic_task`. Verify: `grep -n "periodic_task" tracking/tasks.py` shows only `db_periodic_task`, apart from the docstring's mention of the bare decorators it warns against.

## 3. Final check

- [x] 3.1 Run the full suite with `python manage.py test tracking --settings=django_scraper.settings_test`. Verify: all tests pass, including both new tests.
- [x] 3.2 Run `openspec validate fix-worker-stale-db-connections --strict`. Verify: it reports the change as valid.

## 4. Deploy (operator)

- [x] 4.1 Restart the Railway worker service, then deploy this change. Verify: the worker logs show `dispatch_scheduled_updates` and `drain_metadata_fetch_queue` running each minute with no `OperationalError`, and items lose the `stale` tag after their next scheduled update.
