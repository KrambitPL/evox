# EvoAgentX resolved-issue corpus

This is a deterministic 8 train / 4 dev / 3 held-out evaluation corpus built from
completed, non-pull-request issues in [EvoAgentX/EvoAgentX](https://github.com/EvoAgentX/EvoAgentX).
Every case keeps its source URL, reviewed GitHub timeline resolution evidence, an
`expected_action` separate from the domain `expected_disposition`, required facts,
acceptable citations, and escalation instruction. The public dispositions are strictly
`resolved`, `unresolved`, or `escalate`.

Run `uv run python scripts/fetch_evoagentx_sources.py --output /tmp/evoagentx-issues.json`
to retrieve the 15 live source records for review. The fetcher fails if any chosen
record is open, `not_planned`, a pull request, lacks a closing account, or lacks a
canonical GitHub timeline closing event; it never substitutes another issue.

`heldout-manifest.json` deliberately exposes only provenance and identifiers.
Hand-reviewable held-out bodies are isolated under `release-gate/`; `load_corpus()`
exports only `train` and `dev`, validates held-out provenance through its manifest and
raw-content digest, and never deserializes held-out case bodies. The separate
`evox_api.release.corpus_loader.load_release_cases()` release-evaluator boundary is the
only path that deserializes and returns held-out `EvaluationCase` values.

`LOCK.json` pins canonical SHA-256 digests for the fetched source records and all
curated cases, optimizer cases, the raw held-out content, exact split membership,
documentation anchors, and an aggregate digest. Canonical hashing uses sorted, compact
JSON (`sort_keys=True`, separators `(',', ':')`).
