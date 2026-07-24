# Task 2 report — typed durable jobs and explicit local persistence

## Result

Implemented the explicit `local` and `aws` runtime boundary. Local state is held in a
configured SQLite database with WAL, foreign keys, busy timeout, parameterized writes,
and transactional `BEGIN IMMEDIATE` job status changes. Evidence JSON is persisted under
the configured local root through same-directory temporary files and `os.replace`.

Every job carries a typed `JobCommand`, so long-running routes retain the route subject
and optional run input across process restarts. The API now has `/readyz`; `/healthz`
remains liveness. Integration health can report without constructing a persistence
runtime, while persistence-dependent routes fail closed without explicit configuration.

## TDD evidence

### RED

The focused command was run immediately after adding the required behavior tests:

```text
$ uv run --package evox-api pytest packages/api/tests/contract/test_domain_contracts.py packages/api/tests/contract/test_persistence_and_jobs.py packages/api/tests/integration/test_local_runtime.py -q
ERROR ...test_domain_contracts.py
ImportError: cannot import name 'JobCommand' from 'evox_api.domain.contracts'
ERROR ...test_persistence_and_jobs.py
ImportError: cannot import name 'JobCommand' from 'evox_api.domain.contracts'
ERROR ...test_local_runtime.py
ImportError: cannot import name 'JobCommand' from 'evox_api.domain.contracts'
3 errors during collection
```

This was the expected absence of the typed command and the local runtime adapters.

The compatibility health test was also first run with an incorrect expected fail-closed
message and failed against the established `IntegrationUnavailable` payload; it was then
corrected to preserve that existing persistence error contract.

### GREEN

```text
$ uv run --package evox-api pytest packages/api/tests/contract/test_domain_contracts.py packages/api/tests/contract/test_persistence_and_jobs.py packages/api/tests/integration/test_local_runtime.py -q
20 passed, 1 warning

$ uv run --package evox-api pytest packages/api/tests/contract packages/api/tests/integration/test_local_runtime.py packages/api/tests/unit/test_band_escalation.py -q
38 passed, 1 warning

$ uv run --package evox-api pytest packages/api/tests -q
88 passed, 1 warning

$ uv run --package evox-api ruff check packages/api/src packages/api/tests
All checks passed!
```

`git diff --check` also passed.

## Files changed

- `packages/api/src/evox_api/domain/contracts.py`
- `packages/api/src/evox_api/ports/repositories.py`
- `packages/api/src/evox_api/persistence/local.py`
- `packages/api/src/evox_api/persistence/__init__.py`
- `packages/api/src/evox_api/persistence/aws.py`
- `packages/api/src/evox_api/jobs/local.py`
- `packages/api/src/evox_api/jobs/__init__.py`
- `packages/api/src/evox_api/jobs/dispatcher.py`
- `packages/api/src/evox_api/jobs/worker.py`
- `packages/api/src/evox_api/main.py`
- `packages/api/tests/contract/test_domain_contracts.py`
- `packages/api/tests/contract/test_persistence_and_jobs.py`
- `packages/api/tests/integration/test_local_runtime.py`
- `packages/api/tests/contract/test_public_contracts.py`
- `packages/api/tests/contract/test_openapi_contract.py`
- `packages/api/tests/unit/test_band_escalation.py`

## Design decisions and self-review

- Runtime mode is mandatory and accepts only `local` or `aws`; local database/evidence
  paths must be configured absolute paths. AWS continues through the pre-existing
  `AwsSettings` validation and does not receive any local fallback.
- `LocalStore` owns typed mission, system, evaluation, outcome, candidate, release, and
  job repositories, plus a real artifact store. Payloads are canonical Pydantic JSON.
- The durable local queue uses persisted queued job state. The dispatcher’s
  compare-and-set transaction is the single atomic claim, so a restarted worker cannot
  reprocess an already completed job.
- Clock skew cannot make a persisted job invalid on transition: dispatcher timestamps
  are monotonic relative to the stored update timestamp.
- All long-running API endpoints now construct `JobCommand(subject_id, input_text)`;
  commands are stored both in the canonical job payload and a dedicated SQLite column.
- `/readyz` checks explicit runtime configuration, persistence, worker boundary, and
  the locked corpus file. An application with no configured runtime returns 503.
- Existing direct AWS repositories remain available and use the generalized claimable
  job repository port. No production path imports test fakes or uses in-memory state.

## Concerns

None. The only test warning is FastAPI/Starlette's existing `httpx` deprecation warning.

## Fix round 1 — truthful readiness and local adapter hardening

### RED

After adding the readiness, idle-backoff, URI-escaped artifact, and typed-composition
regression tests, the focused integration test could not import the missing loop helper:

```text
$ uv run --package evox-api pytest packages/api/tests/integration/test_local_runtime.py -q
ImportError: cannot import name 'run_worker_loop' from 'evox_api.jobs.worker'
```

This was the expected missing idle-backoff boundary before implementation.

### GREEN

```text
$ uv run --package evox-api pytest packages/api/tests/integration/test_local_runtime.py packages/api/tests/contract/test_persistence_and_jobs.py packages/api/tests/contract/test_openapi_contract.py -q
20 passed, 1 warning

$ uv run --package evox-api pytest packages/api/tests -q
91 passed, 1 warning

$ uv run --package evox-api ruff check packages/api/src packages/api/tests
All checks passed!
```

`git diff --check` passed.

### Changes and self-review

- `build_runtime_from_environment()` and the worker entry point now accept an injected
  handler registry. A registry must be non-empty for the runtime to be ready; a bare
  Task 2 runtime truthfully reports `/readyz` as 503 until a later task supplies real
  lifecycle handlers.
- The local and AWS worker compositions reject an empty handler registry instead of
  starting workers that would fail every queued job.
- `run_worker_loop()` applies a 50 ms exponential idle backoff capped at one second and
  resets immediately after work. It introduces no fake queue, fallback handler, or
  synthetic work.
- `LocalArtifactStore.get_json()` parses file URIs and URI-decodes their paths before
  strict resolution and configured-root containment checks. This correctly round-trips
  evidence names containing spaces and `#` while rejecting non-local or out-of-root URIs.
- `LocalJobQueue.enqueue()` now requires `Job`, and `LocalJobWorker` receives its
  repository explicitly rather than reaching into queue internals.

### Concerns

None. The same existing FastAPI/Starlette `httpx` deprecation warning remains.

## Fix round 2 — complete published-job coverage

### RED

The readiness regression test first demonstrated that a `RUN`-only handler map was
incorrectly sufficient:

```text
$ uv run --package evox-api pytest packages/api/tests/integration/test_local_runtime.py -q
FAILED test_readyz_reports_only_a_configured_ready_runtime
assert 200 == 503
```

### GREEN

```text
$ uv run --package evox-api pytest packages/api/tests/integration/test_local_runtime.py packages/api/tests/contract/test_persistence_and_jobs.py -q
16 passed, 1 warning

$ uv run --package evox-api pytest packages/api/tests -q
91 passed, 1 warning

$ uv run --package evox-api ruff check packages/api/src packages/api/tests
All checks passed!
```

`git diff --check` passed.

### Change and self-review

- Handler readiness now requires key equality with the complete `JobType` enum, not a
  merely non-empty mapping. This includes all six API-published job types: forge, run,
  evaluation, evolution, promotion, and rollback.
- A partial registry returns `/readyz` 503. The worker’s constructor validation also
  rejects partial or otherwise non-exact registries before composing either local or AWS
  workers.
- The regression test asserts both the partial `RUN`-only failure and the complete
  six-handler registry’s successful readiness and worker-registry validation.

### Concerns

None. Real implementations still belong to Task 3; Task 2 now fail-closes until their
complete registry is injected.
