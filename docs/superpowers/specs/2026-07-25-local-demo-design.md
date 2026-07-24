# Local-first sponsor proof design

Date: 2026-07-25

## Outcome

Evox must run from a developer laptop as a complete governed-learning demo, while still
calling the real configured sponsor services. A successful rehearsal starts the API and
web cockpit locally, processes the locked 15-case EvoAgentX corpus, persists every state
transition, exercises the six sponsor capabilities, and exports one correlated evidence
manifest. Missing provider credentials or a failed sponsor operation stops the affected
stage with an explicit status; no mock, fallback model, invented result, or precomputed
success is permitted.

## Chosen approach

Use an explicit `EVOX_RUNTIME_MODE=local` runtime alongside the existing AWS runtime.
Local mode uses SQLite and a filesystem artifact directory as real durable state and a
durable SQLite job queue processed by the API lifespan. AWS remains the only production
runtime and continues to use DynamoDB, S3, and SQS. Runtime selection is mandatory and
never silently falls back from AWS to local.

This is preferred over requiring AWS for a laptop demo because AWS is unrelated to the
six sponsor capabilities and currently prevents even health checks from running locally.
It is preferred over an in-memory demo server because in-memory state would violate the
project's production-truth rule and would not survive restarts.

## Architecture

### Durable control plane

The `Job` contract carries a typed command identifying the mission, system, candidate, or
release being operated on. The local repository stores missions, systems, outcomes,
candidates, releases, jobs, corpus runs, and evidence references in one configured SQLite
database. Enqueue and claim are transactional. A worker registry contains real handlers
for forge, run, evaluation, evolution, promotion, and rollback; an empty registry is a
configuration failure, not a runnable worker.

The API returns `202` for long operations. The cockpit polls the corresponding job and
then loads the persisted result referenced by the terminal job. API readiness reports the
runtime mode, persistence readiness, worker readiness, corpus lock status, and sponsor
status. `/healthz` remains a process liveness probe; `/readyz` is the demo readiness gate.

### Real workflow and evaluation

A concrete EvoAgentX backend uses the pinned `evoagentx==0.1.4` package and the Pioneer
gateway. Senso supplies cited context before Pioneer inference. Actian records and recalls
outcomes using the configured real VectorAI service and a Pioneer-backed embedding route;
there is no local numeric or hashing fallback. The execution receipt retains provider
correlation IDs, citations, cost, latency, and evidence references.

The corpus becomes a production-readable adapter, not a collection of path strings. Each
case has a domain-compatible expected disposition plus a separate procedural task label.
The source snapshot records GitHub `state_reason=completed` and resolution references.
The lock pins issue IDs, split assignment, source/case hashes, and documentation anchors.
Training sees 8 cases, development evaluation sees 4, and only the release evaluator sees
the 3 held-out cases with three repetitions. The evidence manifest names all 15 unique
issues and records which lifecycle phase used each one.

### Six-sponsor chain

The proof is a correlated chain, not six green badges:

1. Senso retrieves official context for each issue.
2. Pioneer produces the structured resolution through the EvoAgentX workflow.
3. Actian records the outcome and recalls relevant failure/success memory for later cases.
4. Band creates the correlated owner-approval escalation for a promotable candidate and
   the worker resumes only after a valid response from the configured human identity.
5. Guild.ai publishes the exact approved release through its authenticated official CLI
   boundary, reads remote active state, and retains rollback linkage.
6. Replay.io records the browser journey carrying the same mission, candidate, and
   release identifiers; upload is explicit through `EVOX_REPLAY_UPLOAD=true`.

Provider health remains diagnostic. A sponsor is marked `healthy` only when the operation
needed by this proof has succeeded recently. Configuration-only states are `configured`
or `degraded`, never promoted to proof.

### Cockpit

Keep the existing sequential, evidence-led visual identity. Complete its five stages:

- Define: validated mission and locked-corpus summary.
- System: generated graph, immutable digest, and Forge status.
- Trial: 15-case coverage, baseline/candidate metrics, citations, memory receipts, and
  explicit evolution action.
- Gate: held-out repetitions, invariant results, Band approval state, and promotion.
- Operate: Guild active release, Replay evidence, feedback, and rollback.

All five stage controls are semantic links or buttons with stable accessible names. Each
action presents queued/running/succeeded/failed state. Sponsor unavailability disables
only actions that require that sponsor and explains the exact missing integration.

### Configuration and local orchestration

Track `.env.example` with every non-secret key, safe loopback defaults, and comments.
Keep `.env.local` ignored. `make demo-env` creates or validates `.env.local` without
overwriting existing secret values. `make demo-up` starts the real local dependencies and
two app processes, `make demo-check` validates credentials/services/corpus, `make demo`
runs the complete proof, and `make demo-down` stops only resources owned by this project.

Actian runs from its official local image with a project-scoped volume. Local Actian may
run with its documented authentication-disabled loopback mode; the client configuration
must represent that truth explicitly rather than supplying a fake token. Pioneer, Senso,
Band, Guild, and Replay remain their real hosted services. Guild authentication and Band
human identity are external prerequisites that the preflight command diagnoses without
printing secrets.

## Error handling and evidence

Every external call has a bounded timeout, a safe surfaced error, and a provider
correlation receipt where available. The demo manifest is written only after validating
the source corpus, sponsor receipts, case coverage, policy digest, release linkage, and
Replay recording URL. Partial runs remain persisted and are labeled `blocked` or `failed`;
they are never emitted as successful evidence.

Evidence contains no credentials, raw provider headers, or private response payloads.
The manifest records commit SHA, runtime mode, corpus lock digest, issue URLs, sponsor
receipt references, mission/system/candidate/release IDs, metrics, timestamps, and the
commands used to verify it.

## Test strategy

Behavior is built test-first. Unit and contract tests cover the typed job command, SQLite
durability, corpus conversion/hashing, strict runtime selection, and provider receipt
validation. Integration tests run the real local API/worker/store boundary with external
calls replaced only by isolated test adapters. Live sponsor tests are separately gated by
explicit environment flags and call the real configured providers. Playwright proves the
complete local lifecycle; Replay upload is a distinct authorized run of the same journey.

The release gate is `make verify-local-demo`: Python tests, corpus proof, Ruff, web tests,
ESLint, Next build, local integration test, Playwright journey, and evidence-manifest
validation. A credential-free checkout may pass deterministic tests but cannot claim the
live six-sponsor proof.

## Constraints preserved

- Pioneer remains the only production model gateway.
- No provider fallback, mock, fixture, or synthetic result enters a production path.
- All imports remain at module scope.
- Long operations remain durable `202` jobs.
- The candidate cannot mutate permissions, budgets, evaluator, hard constraints, frozen
  cases, or held-out access.
- No credential is committed, logged, placed in browser code, or copied into evidence.
- AWS production behavior is not weakened by the local runtime.
