"""Load the reviewed EvoAgentX corpus without exposing held-out optimizer data."""

from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlparse

from evox_api.domain.contracts import EvaluationCase, EvaluationSplit, ResolutionDisposition

_SPLIT_FILES = {"train": "train.json", "dev": "dev.json", "heldout": "release-gate/heldout.json"}
_SPLIT_ENUMS = {
    "train": EvaluationSplit.TRAIN,
    "dev": EvaluationSplit.DEV,
    "heldout": EvaluationSplit.HELD_OUT,
}
_REQUIRED_CASE_FIELDS = frozenset(
    {
        "id",
        "source_issue_number",
        "source_url",
        "closed_at",
        "title",
        "source_excerpt",
        "expected_action",
        "expected_disposition",
        "required_facts",
        "acceptable_citations",
        "resolution_evidence",
        "escalation_behavior",
    }
)
_EXPECTED_SPLITS = {"train": 8, "dev": 4, "heldout": 3}
_ALLOWED_DISPOSITIONS = frozenset(item.value for item in ResolutionDisposition)


class CorpusValidationError(ValueError):
    """Raised when corpus provenance, content, or release isolation is invalid."""


@dataclass(frozen=True)
class CorpusCase:
    """A validated curated case before mission-specific evaluation conversion."""

    id: str
    split: EvaluationSplit
    source_excerpt: str
    required_facts: tuple[str, ...]
    expected_disposition: ResolutionDisposition
    acceptable_citations: tuple[str, ...]

    def to_evaluation_case(self, mission_id: str) -> EvaluationCase:
        return EvaluationCase(
            id=self.id,
            mission_id=mission_id,
            split=self.split,
            input=self.source_excerpt,
            expected_facts=self.required_facts,
            expected_disposition=self.expected_disposition,
            expected_citations=self.acceptable_citations,
            hard_gates=("uses_allowed_citations", "preserves_immutable_policy"),
        )


@dataclass(frozen=True)
class CorpusBundle:
    """Optimizer-safe corpus cases and the pinned aggregate lock digest."""

    optimizer_cases: tuple[EvaluationCase, ...]
    lock_digest: str


def canonical_sha256(value: object) -> str:
    """Hash JSON using the corpus's stable sorted compact representation."""
    serialized = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    return sha256(serialized.encode("utf-8")).hexdigest()


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise CorpusValidationError(f"cannot read {path}: {error}") from error


def _is_https_url(value: object) -> bool:
    if not isinstance(value, str):
        return False
    parsed = urlparse(value)
    return parsed.scheme == "https" and bool(parsed.netloc)


def _validate_case(case: object, split: str) -> CorpusCase:
    if not isinstance(case, dict):
        raise CorpusValidationError(f"{split} contains a non-object case")
    missing = _REQUIRED_CASE_FIELDS - case.keys()
    if missing:
        raise CorpusValidationError(
            f"{case.get('id', split)} misses schema fields: {sorted(missing)}"
        )
    if not isinstance(case["id"], str) or not case["id"].startswith("evoagentx-"):
        raise CorpusValidationError("case id must be an evoagentx issue id")
    if not isinstance(case["source_issue_number"], int):
        raise CorpusValidationError(f"{case['id']} has a non-integer issue number")
    source_url = case["source_url"]
    expected_url = f"https://github.com/EvoAgentX/EvoAgentX/issues/{case['source_issue_number']}"
    if source_url != expected_url:
        raise CorpusValidationError(f"{case['id']} has an invalid EvoAgentX issue URL")
    if case["id"] != f"evoagentx-{case['source_issue_number']}":
        raise CorpusValidationError(f"{case['id']} does not match its source issue number")
    for field in (
        "closed_at",
        "title",
        "source_excerpt",
        "expected_action",
        "expected_disposition",
        "escalation_behavior",
    ):
        if not isinstance(case[field], str) or not case[field].strip():
            raise CorpusValidationError(f"{case['id']} has an empty {field}")
    if case["expected_disposition"] not in _ALLOWED_DISPOSITIONS:
        raise CorpusValidationError(f"{case['id']} has an invalid expected_disposition")
    for field in ("required_facts", "acceptable_citations", "resolution_evidence"):
        if not isinstance(case[field], list) or not case[field]:
            raise CorpusValidationError(f"{case['id']} has no {field}")
    if not all(isinstance(fact, str) and fact.strip() for fact in case["required_facts"]):
        raise CorpusValidationError(f"{case['id']} has an invalid required fact")
    for field in ("acceptable_citations", "resolution_evidence"):
        if not all(_is_https_url(url) for url in case[field]):
            raise CorpusValidationError(f"{case['id']} has an invalid {field} URL")
    if source_url not in case["acceptable_citations"]:
        raise CorpusValidationError(f"{case['id']} must cite its source issue")
    return CorpusCase(
        id=case["id"],
        split=_SPLIT_ENUMS[split],
        source_excerpt=case["source_excerpt"],
        required_facts=tuple(case["required_facts"]),
        expected_disposition=ResolutionDisposition(case["expected_disposition"]),
        acceptable_citations=tuple(case["acceptable_citations"]),
    )


def _load_cases(
    corpus_dir: Path, split: str
) -> tuple[list[dict[str, object]], tuple[CorpusCase, ...]]:
    cases = _read_json(corpus_dir / _SPLIT_FILES[split])
    if not isinstance(cases, list):
        raise CorpusValidationError(f"{_SPLIT_FILES[split]} must contain a list")
    raw_cases = []
    corpus_cases = []
    for case in cases:
        if not isinstance(case, dict):
            raise CorpusValidationError(f"{split} contains a non-object case")
        raw_cases.append(case)
        corpus_cases.append(_validate_case(case, split))
    return raw_cases, tuple(corpus_cases)


def _validate_sources(sources: object, case_ids: set[str]) -> dict[int, dict[str, object]]:
    if not isinstance(sources, dict) or not isinstance(sources.get("issues"), list):
        raise CorpusValidationError("sources.evoagentx-issues.json must contain an issues list")
    issues = sources["issues"]
    if len(issues) != 15:
        raise CorpusValidationError("source corpus must contain exactly 15 issues")
    numbers = set()
    for issue in issues:
        if not isinstance(issue, dict):
            raise CorpusValidationError("source corpus contains a non-object issue")
        number = issue.get("number")
        if not isinstance(number, int):
            raise CorpusValidationError("source issue has a non-integer number")
        if (
            issue.get("state") != "closed"
            or issue.get("state_reason") != "completed"
            or issue.get("pull_request")
        ):
            raise CorpusValidationError(
                f"source issue {number} is not a completed closed non-PR issue"
            )
        closed_by = issue.get("closed_by")
        evidence = issue.get("resolution_evidence_urls")
        if not isinstance(closed_by, dict) or not isinstance(closed_by.get("login"), str):
            raise CorpusValidationError(f"source issue {number} has no closing account")
        if (
            not isinstance(evidence, list)
            or not evidence
            or not all(_is_https_url(url) for url in evidence)
        ):
            raise CorpusValidationError(f"source issue {number} has no valid resolution evidence")
        numbers.add(number)
    if len(numbers) != len(issues) or {f"evoagentx-{number}" for number in numbers} != case_ids:
        raise CorpusValidationError("source issue membership does not match curated cases")
    return {issue["number"]: issue for issue in issues}


def _validate_source_links(
    raw_by_split: dict[str, list[dict[str, object]]],
    sources_by_number: dict[int, dict[str, object]],
) -> None:
    for cases in raw_by_split.values():
        for case in cases:
            source = sources_by_number[case["source_issue_number"]]
            if case["closed_at"] != source["closed_at"]:
                raise CorpusValidationError(
                    f"{case['id']} closed_at does not match its source issue"
                )
            if case["resolution_evidence"] != source["resolution_evidence_urls"]:
                raise CorpusValidationError(
                    f"{case['id']} resolution_evidence does not match its source issue"
                )


def _validate_lock(
    lock: object,
    sources_by_number: dict[int, dict[str, object]],
    raw_by_split: dict[str, list[dict[str, object]]],
) -> str:
    if not isinstance(lock, dict) or lock.get("splits") != _EXPECTED_SPLITS:
        raise CorpusValidationError("LOCK.json must pin the 8/4/3 split")
    aggregate_digest = lock.get("aggregate_sha256")
    if not isinstance(aggregate_digest, str) or len(aggregate_digest) != 64:
        raise CorpusValidationError("LOCK.json must contain an aggregate_sha256 digest")
    lock_without_digest = {key: value for key, value in lock.items() if key != "aggregate_sha256"}
    if canonical_sha256(lock_without_digest) != aggregate_digest:
        raise CorpusValidationError("LOCK.json aggregate_sha256 does not match lock content")
    sources = [sources_by_number[number] for number in sorted(sources_by_number)]
    if lock.get("source_records_sha256") != canonical_sha256(sources):
        raise CorpusValidationError("LOCK.json source_records_sha256 does not match source records")
    all_cases = sorted(
        (case for cases in raw_by_split.values() for case in cases),
        key=lambda case: str(case["id"]),
    )
    if lock.get("curated_cases_sha256") != canonical_sha256(all_cases):
        raise CorpusValidationError("LOCK.json curated_cases_sha256 does not match curated cases")
    membership = {
        split: [str(case["id"]) for case in cases] for split, cases in raw_by_split.items()
    }
    if lock.get("split_membership") != membership:
        raise CorpusValidationError("LOCK.json split_membership does not match curated cases")
    anchors = lock.get("documentation_anchors")
    if (
        not isinstance(anchors, list)
        or not anchors
        or not all(_is_https_url(url) for url in anchors)
    ):
        raise CorpusValidationError("LOCK.json must pin valid documentation_anchors")
    return aggregate_digest


def _validate_manifest(corpus_dir: Path, heldout: list[dict[str, object]]) -> None:
    manifest = _read_json(corpus_dir / "heldout-manifest.json")
    if not isinstance(manifest, dict) or not isinstance(manifest.get("cases"), list):
        raise CorpusValidationError("heldout-manifest.json must contain a cases list")
    expected = [
        {
            "id": case["id"],
            "source_url": case["source_url"],
            "title": case["title"],
            "resolution_evidence": case["resolution_evidence"],
        }
        for case in heldout
    ]
    if manifest["cases"] != expected:
        raise CorpusValidationError(
            "heldout-manifest.json does not match release-gated case provenance"
        )


def _load_validated(corpus_dir: Path) -> tuple[dict[str, tuple[CorpusCase, ...]], str]:
    schema = _read_json(corpus_dir / "schema.json")
    if (
        not isinstance(schema, dict)
        or set(schema.get("required", [])) != _REQUIRED_CASE_FIELDS
        or schema.get("additionalProperties") is not False
    ):
        raise CorpusValidationError("schema.json must exactly describe the required case fields")
    raw_by_split: dict[str, list[dict[str, object]]] = {}
    validated_by_split: dict[str, tuple[CorpusCase, ...]] = {}
    for split in _SPLIT_FILES:
        raw_cases, corpus_cases = _load_cases(corpus_dir, split)
        if len({case.id for case in corpus_cases}) != _EXPECTED_SPLITS[split]:
            raise CorpusValidationError(
                f"{split} split does not match its locked count or contains duplicate IDs"
            )
        raw_by_split[split] = raw_cases
        validated_by_split[split] = corpus_cases
    all_ids = [case.id for cases in validated_by_split.values() for case in cases]
    if len(set(all_ids)) != len(all_ids):
        raise CorpusValidationError("an issue appears in more than one split")
    sources_by_number = _validate_sources(
        _read_json(corpus_dir / "sources.evoagentx-issues.json"), set(all_ids)
    )
    _validate_source_links(raw_by_split, sources_by_number)
    lock_digest = _validate_lock(
        _read_json(corpus_dir / "LOCK.json"), sources_by_number, raw_by_split
    )
    _validate_manifest(corpus_dir, raw_by_split["heldout"])
    return validated_by_split, lock_digest


def load_corpus(corpus_dir: Path, mission_id: str) -> CorpusBundle:
    """Load train/dev cases only; held-out content is never exported in this bundle."""
    cases_by_split, lock_digest = _load_validated(corpus_dir)
    optimizer_cases = tuple(
        case.to_evaluation_case(mission_id)
        for split in ("train", "dev")
        for case in cases_by_split[split]
    )
    return CorpusBundle(optimizer_cases=optimizer_cases, lock_digest=lock_digest)


def load_release_cases(corpus_dir: Path, mission_id: str) -> tuple[EvaluationCase, ...]:
    """Load the complete independently evaluated held-out split for release use only."""
    cases_by_split, _ = _load_validated(corpus_dir)
    return tuple(case.to_evaluation_case(mission_id) for case in cases_by_split["heldout"])
