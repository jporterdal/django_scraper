## ADDED Requirements

### Requirement: The background worker recovers from dropped database connections
The background worker SHALL NOT reuse a database connection from one task run to the next once that connection is broken or past its configured lifetime. If the database closes the worker's connections (for example during a database restart, maintenance, or a network interruption), later task runs SHALL open a new connection and continue normally, without the worker process being restarted. At most, the task runs already in progress when the connection was lost MAY fail.

#### Scenario: Scheduled updates resume after the database drops connections
- **WHEN** the worker is running and the database closes all of its open connections between two once-a-minute schedule checks
- **THEN** the next schedule check reads the schedules successfully and dispatches any due updates, without the worker being restarted

#### Scenario: One failed run does not poison later runs on the same worker
- **WHEN** a task run fails because its database connection was closed
- **THEN** the next task run handled by that same worker thread uses a new connection and does not fail with a closed-connection error

#### Scenario: Every background task is covered
- **WHEN** any background task runs in the worker (per-item-source fetch units, metadata fetches, the schedule check, or the metadata queue drain)
- **THEN** stale or broken database connections are recycled both before and after that run
