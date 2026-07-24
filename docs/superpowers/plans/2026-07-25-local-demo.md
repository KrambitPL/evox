# Local Demo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the complete Evox learning-and-release demo on a laptop with durable local state, 15 real completed GitHub issues, and one correlated proof chain through Pioneer, Senso, Actian, Band, Guild.ai, and Replay.io.

**Architecture:** `EVOX_RUNTIME_MODE` selects either the existing AWS runtime or an explicit SQLite/filesystem local runtime; it never falls back between them. Typed durable jobs invoke a composed application service that loads the locked corpus, executes a real EvoAgentX/Pioneer/Senso/Actian workflow, gates promotion through Band and Guild, and attaches Replay evidence. The Next.js cockpit drives and renders this persisted lifecycle.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, SQLite, EvoAgentX 0.1.4, Pioneer, Senso, Actian VectorAI, Band SDK, Guild CLI, pytest, Ruff, Next.js App Router, React 19, pnpm 11, Vitest, Playwright, Replay.

## Global Constraints

- Production uses Pioneer only; never add CLIProxyAPI, OpenAI, Azure, or another model fallback.
- Production and local demo paths use real configured integrations and real persisted state. Test doubles remain under test directories only.
- `EVOX_RUNTIME_MODE=aws` uses DynamoDB/S3/SQS. `EVOX_RUNTIME_MODE=local` uses configured SQLite/filesystem storage. Missing or unknown mode fails closed.
- Long forge, run, evaluation, evolution, promotion, and rollback operations return a durable `202` `Job` with a typed command.
- No candidate may change hard constraints, permissions, evaluator, frozen cases, held-out access, or budgets.
- The corpus contains 15 unique non-PR GitHub issues whose persisted `state_reason` is `completed`, split exactly 8 train / 4 dev / 3 held-out.
- Guild publication occurs only after a valid Band response from the configured human and a promote release decision.
- Replay upload requires `EVOX_REPLAY_UPLOAD=true`; no upload is implicit.
- All Python imports are at module scope; Python commands use `uv run` or Make; JavaScript commands use pnpm.
- Credentials never enter source, logs, browser bundles, screenshots, recordings, or evidence manifests.

---

### Task 1: Make the 15-issue corpus executable and provable

**Files:**
- Modify: `scripts/fetch_evoagentx_sources.py`
- Modify: `scripts/validate_corpus.py`
- Create: `packages/api/src/evox_api/corpus/__init__.py`
- Create: `packages/api/src/evox_api/corpus/loader.py`
- Create: `packages/api/src/evox_api/release/corpus_loader.py`
- Modify: `corpus/schema.json`
- Modify: `corpus/train.json`
- Modify: `corpus/dev.json`
- Modify: `corpus/release-gate/heldout.json`
- Modify: `corpus/heldout-manifest.json`
- Modify: `corpus/sources.evoagentx-issues.json`
- Modify: `corpus/LOCK.json`
- Modify: `corpus/README.md`
- Modify: `tests/corpus/test_validate_corpus.py`
- Create: `packages/api/tests/unit/test_corpus_loader.py`
- Create: `packages/api/tests/unit/test_release_corpus.py`

**Interfaces:**
- Consumes: `EvaluationCase`, `EvaluationSplit`, and `ResolutionDisposition` from `evox_api.domain.contracts`.
- Produces: public optimizer-safe `CorpusCase`, `CorpusBundle`, and
  `load_corpus(corpus_dir: Path, mission_id: str) -> CorpusBundle`; evaluator-only
  `evox_api.release.corpus_loader.load_release_cases(source: ReleaseCorpusSource,
  mission_id: str) -> tuple[EvaluationCase, ...]`; and a lock digest exposed as
  `CorpusBundle.lock_digest`.

- [ ] **Step 1: Write failing provenance and conversion tests**

Add tests that require all 15 source records to be non-PR, `closed`, and
`state_reason == "completed"`; require each curated case to carry an
`expected_action`, a domain-compatible `expected_disposition`, and at least one
`resolution_evidence` URL; require exact 8/4/3 unique splits; require source and
case SHA-256 values to match `LOCK.json`; and require all 15 cases to convert to
`EvaluationCase` with the requested `mission_id`. Assert that optimizer loading
cannot return held-out cases and that release loading returns exactly three.

- [ ] **Step 2: Run the focused tests and confirm the existing corpus fails**

Run:

```zsh
uv run pytest tests/corpus/test_validate_corpus.py packages/api/tests/unit/test_corpus_loader.py -q
```

Expected: failures naming missing `state_reason`, hashes, valid dispositions, and
`evox_api.corpus`.

- [ ] **Step 3: Persist real resolution evidence and separate task labels from dispositions**

Extend the GitHub fetcher to retain `state_reason`, `closed_by.login`, and canonical
resolution URLs obtained from the issue timeline/events API. Reject `not_planned`, open,
or pull-request records. Refetch the exact fixed issue-number list into
`sources.evoagentx-issues.json`; do not substitute cases. Rename each existing procedural
`expected_disposition` value to `expected_action`, add an `expected_disposition` whose
value is one of `resolved`, `unresolved`, or `escalate`, and attach the reviewed real
resolution evidence URLs.

- [ ] **Step 4: Implement the corpus loader and content lock**

The public corpus loader reads and deserializes train/dev only. It validates held-out
provenance through the public manifest and a raw whole-file digest, without parsing or
returning held-out case bodies. Validate and deserialize the complete held-out file only
inside the evaluator-only `evox_api.release.corpus_loader` module. Calculate canonical SHA-256
hashes from sorted compact JSON, and make `LOCK.json` pin source records, curated cases,
split membership, documentation anchors, and the aggregate digest. Map fields as:

```python
EvaluationCase(
    id=case.id,
    mission_id=mission_id,
    split=case.split,
    input=case.source_excerpt,
    expected_facts=case.required_facts,
    expected_disposition=case.expected_disposition,
    expected_citations=case.acceptable_citations,
    hard_gates=("uses_allowed_citations", "preserves_immutable_policy"),
)
```

Public optimizer loading returns train or dev only and the `evox_api.corpus` package does
not import or export the release loader. The lifecycle injects the resulting train/dev
bundle into the optimizer without giving it a corpus directory. The release loader is a
separate evaluator-only module and never exports held-out contents through
`CorpusBundle.optimizer_cases`.

- [ ] **Step 5: Verify, refresh documentation, and commit**

Run:

```zsh
uv run python scripts/validate_corpus.py
uv run pytest tests/corpus/test_validate_corpus.py packages/api/tests/unit/test_corpus_loader.py -q
uv run ruff check scripts tests/corpus packages/api/src/evox_api/corpus packages/api/tests/unit/test_corpus_loader.py
```

Expected: `validated 15 completed cases: {'train': 8, 'dev': 4, 'heldout': 3}` and all
tests/lint passing. Commit as `feat: make resolved issue corpus executable`.

---

### Task 2: Add typed durable jobs and explicit local persistence

**Files:**
- Modify: `packages/api/src/evox_api/domain/contracts.py`
- Modify: `packages/api/src/evox_api/ports/repositories.py`
- Create: `packages/api/src/evox_api/persistence/local.py`
- Modify: `packages/api/src/evox_api/persistence/__init__.py`
- Create: `packages/api/src/evox_api/jobs/local.py`
- Modify: `packages/api/src/evox_api/jobs/dispatcher.py`
- Modify: `packages/api/src/evox_api/jobs/worker.py`
- Modify: `packages/api/src/evox_api/main.py`
- Modify: `packages/api/tests/contract/test_domain_contracts.py`
- Modify: `packages/api/tests/contract/test_persistence_and_jobs.py`
- Create: `packages/api/tests/integration/test_local_runtime.py`

**Interfaces:**
- Consumes: all frozen domain models and repository ports.
- Produces: `JobCommand(subject_id: Identifier, input_text: str | None)`,
  `LocalStore`, typed local repositories, `LocalJobQueue`, `LocalJobWorker`,
  `build_runtime_from_environment()`, and `/readyz`.

- [ ] **Step 1: Write failing job reconstruction and restart-durability tests**

Require every `Job` to carry a `JobCommand`. Create a temporary configured SQLite file,
save a mission/system/job through one `LocalStore`, close it, open a second instance, and
assert the exact frozen models are readable. Enqueue a job, atomically claim it once,
restart the worker, and assert completed status/result survives. Assert unknown or absent
`EVOX_RUNTIME_MODE` raises `PersistenceConfigurationError`; assert `local` requires
absolute `EVOX_LOCAL_DATABASE_PATH` and `EVOX_LOCAL_EVIDENCE_DIR` paths; assert `aws`
still requires the existing AWS inputs.

- [ ] **Step 2: Run focused tests and observe failures**

Run:

```zsh
uv run --package evox-api pytest packages/api/tests/contract/test_domain_contracts.py packages/api/tests/contract/test_persistence_and_jobs.py packages/api/tests/integration/test_local_runtime.py -q
```

Expected: failures for absent `JobCommand`, local persistence, runtime selection, and
readiness.

- [ ] **Step 3: Implement the SQLite repositories and durable local queue**

Use `sqlite3` with WAL mode, foreign keys, busy timeout, parameterized SQL, canonical
Pydantic JSON payloads, and transactional `BEGIN IMMEDIATE` claim operations. Store model
type, ID, payload, status, created/updated timestamps, and job command. The filesystem
artifact store uses atomic same-directory temporary writes plus `os.replace`, rejects
absolute/traversal keys, and returns `file://` references under the configured evidence
root. These are real local adapters, never imported from tests.

- [ ] **Step 4: Make runtime selection explicit and jobs reconstructable**

Change every long-running route to enqueue a job whose command retains the route subject
and run input. `ApplicationRuntime` includes system/outcome/release/evaluation repositories
and a worker readiness function. `/healthz` remains process liveness. `/readyz` returns
503 unless persistence, worker registry, corpus lock, and required runtime configuration
are ready. Integration health must not require AWS construction before it can report.

- [ ] **Step 5: Verify and commit**

Run:

```zsh
uv run --package evox-api pytest packages/api/tests/contract packages/api/tests/integration/test_local_runtime.py -q
uv run --package evox-api ruff check packages/api/src packages/api/tests
```

Expected: all focused tests and Ruff pass. Commit as
`feat: add durable explicit local runtime`.

---

### Task 3: Compose the real learning lifecycle and sponsor chain

**Files:**
- Create: `packages/api/src/evox_api/adapters/evoagentx/pioneer_llm.py`
- Create: `packages/api/src/evox_api/adapters/evoagentx/graph_codec.py`
- Create: `packages/api/src/evox_api/adapters/evoagentx/benchmark.py`
- Create: `packages/api/src/evox_api/adapters/evoagentx/backend.py`
- Modify: `packages/api/src/evox_api/adapters/evoagentx/__init__.py`
- Modify: `packages/api/src/evox_api/adapters/pioneer/gateway.py`
- Create: `packages/api/src/evox_api/adapters/guild/cli.py`
- Modify: `packages/api/src/evox_api/adapters/guild/__init__.py`
- Modify: `packages/api/src/evox_api/adapters/actian/outcome_memory.py`
- Modify: `packages/api/src/evox_api/integrations.py`
- Create: `packages/api/src/evox_api/application/__init__.py`
- Create: `packages/api/src/evox_api/application/lifecycle.py`
- Create: `packages/api/src/evox_api/application/composition.py`
- Create: `packages/release-evaluator/pyproject.toml`
- Create: `packages/release-evaluator/src/evox_release_evaluator/__init__.py`
- Create: `packages/release-evaluator/src/evox_release_evaluator/main.py`
- Create: `packages/release-evaluator/tests/test_release_boundary.py`
- Create: `Dockerfile.release-evaluator`
- Modify: `Dockerfile.api`
- Modify: `pyproject.toml`
- Modify: `packages/api/pyproject.toml`
- Modify: `uv.lock`
- Modify: `packages/api/src/evox_api/jobs/worker.py`
- Modify: `packages/api/src/evox_api/main.py`
- Create: `packages/api/tests/unit/test_pioneer_evoagentx_backend.py`
- Create: `packages/api/tests/unit/test_guild_cli.py`
- Create: `packages/api/tests/integration/test_learning_lifecycle.py`
- Modify: `packages/api/tests/integration/test_runtime_composition.py`

**Interfaces:**
- Consumes: Task 1 `CorpusBundle`; Task 2 repositories, queue, `JobCommand`; existing
  `EvoAgentXEngine`, sponsor ports, evaluation comparison, and release gate.
- Produces: `PioneerEvoAgentXLLM`, `SdkEvoAgentXBackend`,
  `EvoxIssueBenchmark`, `GuildCliPublicationClient`,
  `LifecycleService.handlers() -> Mapping[JobType, JobHandler]`, and a complete
  `ApplicationRuntime` composition.

- [ ] **Step 1: Write failing tests for a correlated lifecycle**

The integration test uses only test-directory doubles for external networks but real
`WorkFlowGenerator`, `SequentialWorkFlowGraph`, `AgentManager`, `WorkFlow.async_execute`,
`SEWOptimizer`, `EvoAgentXEngine`, corpus conversion, SQLite persistence, dispatcher,
evaluator, and release gate. It must execute forge -> baseline train/dev run -> SEW
evolution -> dev and three-repeat held-out evaluation -> Band approval -> Guild
publication -> rollback. Assert
15 unique issue IDs, immutable digest equality at every stage, Actian record calls for
every outcome, Senso citations on every successful resolution, Pioneer correlation IDs,
Band correlation ID, Guild release/rollback IDs, and terminal job result references.
Also assert any missing sponsor stops the relevant job with `FAILED` and an explicit safe
integration name.

Add a boundary test that builds/inspects the ordinary API worker package without the
release-evaluator package or `corpus/release-gate`, launches the evaluator through its
separate console process with an explicitly injected `ReleaseCorpusSource`, and asserts
the optimizer child receives only serialized train/dev `CorpusBundle` data: no corpus
directory, source snapshot, held-out file, release capability, or release-module import
path.

- [ ] **Step 2: Run focused tests and observe missing composition failures**

Run:

```zsh
uv run --package evox-api pytest packages/api/tests/unit/test_pioneer_evoagentx_backend.py packages/api/tests/unit/test_guild_cli.py packages/api/tests/integration/test_learning_lifecycle.py -q
```

Expected: import/behavior failures for the concrete backend, Guild client, and handler
registry.

- [ ] **Step 3: Implement the pinned EvoAgentX/Pioneer/Senso execution backend**

Pin the SDK's declared production tool dependencies so `evoagentx.models` imports without
stubs. `PioneerEvoAgentXLLM` subclasses EvoAgentX `BaseLLM`, preserves every system/user/
assistant message and supports both the SDK's synchronous generation path and asynchronous
execution path through the same Pioneer request parser, retry policy, and receipt ledger.
Require an explicit `PIONEER_MODEL` and verify it appears in `/models`; selecting the first
available model is forbidden.

`SdkEvoAgentXBackend.generate` must call `WorkFlowGenerator.generate_workflow`, reject a
cyclic/nonlinear result, convert it to a real `SequentialWorkFlowGraph`, and durably store
the complete adapter-private `get_graph_info()` document needed after restart. Execution
must reload that document, configure `AgentManager.add_agents_from_workflow`, and call
`WorkFlow.async_execute(..., extract_output=False)`. Execution retrieves cited Senso
context first, recalls Actian memory, validates the workflow's structured result, scores
it, persists the receipt, and records it in Actian.

Evolution must use real `EvoxIssueBenchmark`, `Evaluator`, and `SEWOptimizer` objects with
train/dev cases only. Configure `repr_scheme="yaml"`, `optimize_mode="prompt"`, and
`order="first-order"`; this pinned SDK path serializes trusted graph context but never
calls the raw-`eval` structure parser. Do not permit the SDK to add/remove tasks,
change models/capabilities/schemas, or evaluate a candidate before Evox invariant checks.
Drive the public `evaluate`, snapshot, `step`, and restore operations explicitly so SDK
exceptions propagate instead of being swallowed by `optimize()`.

Move held-out deserialization from the API package into the separate
`evox-release-evaluator` workspace package. The standard API/optimizer image must not copy
or install that package and must not copy `corpus/release-gate` or the full source snapshot.
It sends the frozen candidate/system IDs and artifact references to the evaluator process;
the evaluator alone receives the release source capability and returns a signed evaluation
artifact. Local mode launches the same separate console boundary with a sanitized
environment. Never run candidate/optimizer code inside the evaluator process.

- [ ] **Step 4: Implement operational sponsor clients**

Add a Pioneer embeddings call using the exact configured
`EVOX_PIONEER_EMBEDDING_MODEL`; validate returned vector length before Actian use. Allow
Actian's access token to be absent only when all of these are true:
`EVOX_RUNTIME_MODE=local`, `ACTIAN_VECTORAI_TLS=false`, and the parsed host is loopback;
pass the official client's documented unauthenticated value rather than inventing a
credential. The Guild client invokes an argument-vector subprocess for `guild auth
status`, save/publish, get, versions, and activate, parses a machine-readable receipt,
uses a bounded timeout, and never uses `shell=True` or logs stdout containing credentials.
Band must use the existing SDK port and configured human identity.

- [ ] **Step 5: Register real handlers and persist evidence**

Forge loads a mission and saves the generated system. Trial executes all train cases and
the dev baseline. Evolution uses only train/dev outcomes. Evaluation compares baseline
and candidate on dev, freezes the candidate, then performs three repetitions of each
held-out case. Promotion creates the deterministic decision, pauses on Band when owner
review is required, publishes only after approval, and reconciles Guild remote state.
Rollback activates exactly the approved rollback linkage. Each handler writes one
redacted JSON evidence artifact and returns its reference.

- [ ] **Step 6: Verify and commit**

Run:

```zsh
uv run --package evox-api pytest packages/api/tests/unit packages/api/tests/integration/test_learning_lifecycle.py packages/api/tests/integration/test_runtime_composition.py -q
uv run --package evox-api ruff check packages/api/src packages/api/tests
```

Expected: all focused tests and Ruff pass. Commit as
`feat: compose real sponsor learning lifecycle`.

---

### Task 4: Expose lifecycle resources and complete the five-stage cockpit

**Files:**
- Modify: `packages/api/src/evox_api/main.py`
- Modify: `packages/api/tests/contract/test_openapi_contract.py`
- Modify: `packages/web/lib/api.ts`
- Create: `packages/web/lib/lifecycle.ts`
- Create: `packages/web/lib/lifecycle.test.ts`
- Modify: `packages/web/app/actions.ts`
- Modify: `packages/web/app/page.tsx`
- Modify: `packages/web/components/cockpit.tsx`
- Modify: `packages/web/app/styles.css`
- Modify: `packages/web/e2e/accessibility.spec.ts`
- Modify: `packages/web/e2e/evox-journey.spec.ts`
- Modify: `packages/web/e2e/responsive-and-fail-closed.spec.ts`

**Interfaces:**
- Consumes: persisted API resources and job result references from Tasks 2-3.
- Produces: resource reads for systems/outcomes/releases/demo proof, server actions for all
  lifecycle mutations, and an accessible five-stage owner journey.

- [ ] **Step 1: Write failing API contract, Vitest, and Playwright expectations**

Add contract assertions for `GET /v1/systems/{id}`, `GET /v1/runs/{id}`,
`GET /v1/releases/{id}`, and `GET /v1/missions/{id}/proof`. Add TypeScript tests for job
polling terminating on success/failure/timeout and preserving safe error messages. Update
Playwright to require semantic owner-workflow navigation, visible sponsor operational
states, Forge/Run trial/Evolve/Evaluate/Approve/Promote/Rollback actions, 15-case coverage,
and the same mission/candidate/release IDs across stages.

- [ ] **Step 2: Run tests and observe current empty-state failures**

Run:

```zsh
uv run --package evox-api pytest packages/api/tests/contract/test_openapi_contract.py -q
pnpm --filter @evox/web test
EVOX_E2E_BASE_URL=http://127.0.0.1:3000 pnpm --filter @evox/web test:e2e
```

Expected: resource routes, polling behavior, semantic navigation, and lifecycle controls
are absent.

- [ ] **Step 3: Add resource reads and server actions**

API resource reads return only persisted state and 404 when absent. Next server actions
create the mutation, poll with a 60-second default deadline and bounded backoff, then load
the typed result. Mark the home page dynamic so runtime `EVOX_API_BASE_URL` is honored;
do not bake sponsor health into static HTML. Keep API access server-side.

- [ ] **Step 4: Complete the cockpit without changing its visual thesis**

Preserve the existing palette, typography, numbered sequential rail, and evidence-led
copy. Replace empty states with compact real records: graph/digest; 15-issue split and
metrics; candidate diffs and held-out repetitions; Band/release decision; Guild/Replay
release operations. Use one live region per action, `role="alert"` for failures, clear
keyboard focus, reduced-motion support, and responsive controls. Never render invented
metrics or substitute absent records.

- [ ] **Step 5: Verify and commit**

Run:

```zsh
uv run --package evox-api pytest packages/api/tests/contract/test_openapi_contract.py -q
pnpm --filter @evox/web test
pnpm --filter @evox/web lint
pnpm --filter @evox/web build
```

Expected: all commands pass and Next reports `/` as dynamic. Commit as
`feat: complete local demo cockpit journey`.

---

### Task 5: Add safe local orchestration, environment contract, and proof gate

**Files:**
- Create: `.env.example`
- Modify: `.gitignore`
- Create: `compose.local.yml`
- Create: `scripts/demo_env.sh`
- Create: `scripts/demo_up.sh`
- Create: `scripts/demo_down.sh`
- Create: `scripts/demo_check.py`
- Create: `scripts/demo_proof.py`
- Create: `scripts/tests/test_demo_scripts.sh`
- Modify: `packages/api/pyproject.toml`
- Modify: `Makefile`
- Modify: `packages/web/playwright.config.ts`
- Modify: `packages/web/package.json`
- Modify: `pnpm-lock.yaml`
- Modify: `docs/operations/replay-browser-qa.md`
- Create: `docs/operations/local-demo.md`
- Create: `packages/api/tests/integration/test_demo_preflight.py`

**Interfaces:**
- Consumes: completed API/web lifecycle and all provider settings.
- Produces: `make demo-env`, `make demo-check`, `make demo-up`, `make demo`,
  `make demo-down`, and `make verify-local-demo`.

- [ ] **Step 1: Write failing script and preflight tests**

In a temporary repository copy, assert `demo-env` creates `.env.local` with mode, absolute
local data paths, loopback API/web URLs, Actian loopback settings, corpus path, and every
required provider key name while preserving an existing secret line byte-for-byte. Assert
preflight reports key names/statuses only, rejects empty/invalid provider credentials,
requires Guild authenticated state, validates the Band human identity through a read API,
checks the real Actian health endpoint, and validates the 15-case lock. Assert down only
targets this compose project and recorded PIDs.

- [ ] **Step 2: Run focused tests and observe missing commands**

Run:

```zsh
./scripts/tests/test_demo_scripts.sh
uv run --package evox-api pytest packages/api/tests/integration/test_demo_preflight.py -q
```

Expected: failures because the scripts, env contract, and Make targets do not exist.

- [ ] **Step 3: Implement idempotent configuration and owned process orchestration**

Track no values in `.env.example`. `demo-env` merges only missing key names into ignored
`.env.local`, sets permissions to `0600`, and never copies or prints values. Compose starts
the official Actian VectorAI image only, bound to loopback with a project-scoped named
volume. App scripts load `.env.local` without tracing, start uvicorn and Next through
`uv run`/pnpm, write PIDs under ignored `.evox/run`, wait on readiness, and clean only
those PIDs/compose resources. Add uvicorn as a locked API dependency and pin
`replayio@1.8.2` as a web development dependency so `pnpm exec replayio install` is
reproducible without npm, npx, or an unpinned `pnpm dlx` download.

- [ ] **Step 4: Implement preflight and correlated proof validation**

Preflight makes read-only authenticated calls and prints a six-row status table plus
corpus/runtime readiness without secret values. `demo` creates the canonical mission,
waits through the complete lifecycle, requires all 15 unique case IDs, requires successful
operational receipts for Pioneer/Senso/Actian/Band/Guild, runs Playwright, and when upload
is authorized requires a Replay recording URL. `demo_proof.py` validates and writes
`evidence/local/<timestamp>-demo-proof.json`; a blocked run writes a separately labelled
diagnostic report and exits nonzero.

- [ ] **Step 5: Make deterministic verification comprehensive**

`make verify-local-demo` runs API unit/contract/integration tests, root corpus tests,
Ruff across API/scripts/tests, web Vitest/ESLint/build, the script contract test, a local
API+web Playwright journey, and evidence validation. Live provider operations remain under
`make demo` and require explicit real configuration.

- [ ] **Step 6: Verify, document, and commit**

Run:

```zsh
make install
./scripts/tests/test_demo_scripts.sh
make test-unit test-contract test-integration lint build
uv run pytest tests/corpus packages/api/tests/integration/test_demo_preflight.py -q
pnpm --filter @evox/web test
pnpm --filter @evox/web lint
make demo-env
make demo-check
```

Expected: deterministic commands pass; `demo-check` reports each real missing external
prerequisite by name and exits nonzero until configured. Commit as
`feat: add reproducible local demo orchestration`.

---

### Task 6: Exercise the real providers and publish the local proof

**Files:**
- Modify locally only, ignored: `.env.local`
- Create after a successful run: `evidence/local/<timestamp>-demo-proof.json`
- Create: `evidence/local/README.md`
- Create: `claude-docs/2026-07-25-local-demo-decisions.md`

**Interfaces:**
- Consumes: the five public Make targets from Task 5 and real configured provider accounts.
- Produces: a redacted, validated proof manifest for the exact tested Git SHA.

- [ ] **Step 1: Populate only discoverable/configured environment values**

Run `make demo-env`, retain the existing real Pioneer/Senso/Band/Replay secret values
without printing them, derive non-secret Band and Guild identities through authenticated
read commands, and configure the official loopback Actian service. Do not invent values.
When authenticated Guild state has no agent, use the reviewed `guild agent init` command
to create exactly `evox-issue-resolver-release-inspector` in an ignored setup directory,
then record its returned real agent ID; do not let Guild initialize a nested repository
inside the tracked source tree. If Guild or Band still requires provider-side human action,
record that exact blocker and continue all deterministic work.

- [ ] **Step 2: Run preflight until every sponsor is operationally ready**

Run `make demo-check`. Expected success output names 15 completed cases and six operational
provider prerequisites without displaying credentials.

- [ ] **Step 3: Run the complete local demo and Replay recording**

Run:

```zsh
make demo-up
make demo
EVOX_REPLAY_UPLOAD=true make test-replay
make demo-down
```

Expected: the learning lifecycle and browser journey pass, Guild publishes/reconciles the
approved release, rollback is verified, Replay uploads, and one correlated manifest is
written.

- [ ] **Step 4: Run the final release gate and commit evidence**

Run `make verify-local-demo`, validate that the tree contains no secret values, and write
the dated decision/tradeoff note. Commit only the redacted proof/README/decision record as
`docs: record verified local sponsor demo`.

- [ ] **Step 5: Review and authorized push**

Run the full branch review, fix all critical/important findings, verify the remote owner is
`KrambitPL`, ensure the branch is clean, and push `codex/local-demo`. Never write to
`SentimentAILtd`.
