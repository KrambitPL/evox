"""Release-evaluator-only deserialization for the held-out evaluation corpus."""

from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Protocol, runtime_checkable

from evox_api.corpus.loader import (
    _EXPECTED_SPLITS,
    CorpusCase,
    CorpusValidationError,
    _PublicCorpusValidation,
    _validate_case,
    _validate_public_corpus,
    _validate_source_links,
    canonical_sha256,
)
from evox_api.domain.contracts import EvaluationCase

_HELDOUT_PATH = Path("release-gate/heldout.json")


@runtime_checkable
class ReleaseCorpusSource(Protocol):
    """Capability supplied only to the independent release-evaluator composition."""

    def validated_public_corpus(self) -> _PublicCorpusValidation: ...

    def read_heldout_bytes(self) -> bytes: ...


@dataclass(frozen=True)
class FilesystemReleaseCorpusSource:
    """Release-worker capability for a configured local corpus directory."""

    _corpus_dir: Path

    def validated_public_corpus(self) -> _PublicCorpusValidation:
        return _validate_public_corpus(self._corpus_dir)

    def read_heldout_bytes(self) -> bytes:
        try:
            return (self._corpus_dir / _HELDOUT_PATH).read_bytes()
        except OSError as error:
            raise CorpusValidationError(f"cannot read held-out corpus: {error}") from error


def _load_heldout_cases(source: ReleaseCorpusSource) -> tuple[CorpusCase, ...]:
    if not isinstance(source, ReleaseCorpusSource):
        raise TypeError("release loading requires an explicit ReleaseCorpusSource capability")
    validated = source.validated_public_corpus()
    raw_heldout_bytes = source.read_heldout_bytes()
    _validate_heldout_content_digest(validated, raw_heldout_bytes)
    try:
        raw_cases = json.loads(raw_heldout_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CorpusValidationError(f"cannot decode held-out corpus: {error}") from error
    if not isinstance(raw_cases, list):
        raise CorpusValidationError("release-gate/heldout.json must contain a list")
    cases = tuple(_validate_case(case, "heldout") for case in raw_cases)
    if len({case.id for case in cases}) != _EXPECTED_SPLITS["heldout"]:
        raise CorpusValidationError(
            "heldout split does not match its locked count or contains duplicate IDs"
        )
    manifest = validated.heldout_manifest
    if [case.id for case in cases] != [str(case["id"]) for case in manifest]:
        raise CorpusValidationError(
            "heldout corpus does not match release-gated manifest membership"
        )
    raw_case_objects = [case for case in raw_cases if isinstance(case, dict)]
    _validate_source_links({"heldout": raw_case_objects}, validated.sources_by_number)
    _validate_full_case_digest(validated, raw_case_objects)
    return cases


def _validate_full_case_digest(
    validated: _PublicCorpusValidation,
    raw_heldout_cases: list[dict[str, object]],
) -> None:
    all_cases = sorted(
        [case for cases in validated.raw_optimizer_cases.values() for case in cases]
        + raw_heldout_cases,
        key=lambda case: str(case["id"]),
    )
    if validated.lock.get("curated_cases_sha256") != canonical_sha256(all_cases):
        raise CorpusValidationError("LOCK.json curated_cases_sha256 does not match curated cases")


def _validate_heldout_content_digest(
    validated: _PublicCorpusValidation, raw_heldout_bytes: bytes
) -> None:
    if validated.lock.get("heldout_content_sha256") != sha256(raw_heldout_bytes).hexdigest():
        raise CorpusValidationError(
            "LOCK.json heldout_content_sha256 does not match release corpus"
        )


def load_release_cases(source: ReleaseCorpusSource, mission_id: str) -> tuple[EvaluationCase, ...]:
    """Deserialize all held-out cases exclusively for an independent release evaluator."""
    return tuple(case.to_evaluation_case(mission_id) for case in _load_heldout_cases(source))
