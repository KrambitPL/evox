"""Release-evaluator-only deserialization for the held-out evaluation corpus."""

from __future__ import annotations

from pathlib import Path

from evox_api.corpus.loader import (
    _EXPECTED_SPLITS,
    _HELDOUT_PATH,
    CorpusCase,
    CorpusValidationError,
    _load_heldout_manifest,
    _PublicCorpusValidation,
    _read_json,
    _validate_case,
    _validate_public_corpus,
    _validate_source_links,
    canonical_sha256,
)
from evox_api.domain.contracts import EvaluationCase


def _load_heldout_cases(corpus_dir: Path) -> tuple[CorpusCase, ...]:
    validated = _validate_public_corpus(corpus_dir)
    raw_cases = _read_json(corpus_dir / _HELDOUT_PATH)
    if not isinstance(raw_cases, list):
        raise CorpusValidationError("release-gate/heldout.json must contain a list")
    cases = tuple(_validate_case(case, "heldout") for case in raw_cases)
    if len({case.id for case in cases}) != _EXPECTED_SPLITS["heldout"]:
        raise CorpusValidationError(
            "heldout split does not match its locked count or contains duplicate IDs"
        )
    manifest = _load_heldout_manifest(corpus_dir)
    if [case.id for case in cases] != [str(case["id"]) for case in manifest]:
        raise CorpusValidationError(
            "heldout corpus does not match release-gated manifest membership"
        )
    raw_case_objects = [case for case in raw_cases if isinstance(case, dict)]
    _validate_source_links({"heldout": raw_case_objects}, validated.sources_by_number)
    _validate_full_case_digest(validated, raw_case_objects)
    return cases


def _validate_full_case_digest(
    validated: _PublicCorpusValidation, raw_heldout_cases: list[dict[str, object]]
) -> None:
    all_cases = sorted(
        [case for cases in validated.raw_optimizer_cases.values() for case in cases]
        + raw_heldout_cases,
        key=lambda case: str(case["id"]),
    )
    if validated.lock.get("curated_cases_sha256") != canonical_sha256(all_cases):
        raise CorpusValidationError("LOCK.json curated_cases_sha256 does not match curated cases")


def load_release_cases(corpus_dir: Path, mission_id: str) -> tuple[EvaluationCase, ...]:
    """Deserialize all held-out cases exclusively for an independent release evaluator."""
    return tuple(case.to_evaluation_case(mission_id) for case in _load_heldout_cases(corpus_dir))
