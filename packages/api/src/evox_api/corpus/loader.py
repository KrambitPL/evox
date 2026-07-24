"""Load optimizer-safe corpus data without deserializing held-out case bodies."""

from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlparse

from evox_api.domain.contracts import EvaluationCase, EvaluationSplit, ResolutionDisposition

_OPTIMIZER_SPLIT_FILES = {"train": "train.json", "dev": "dev.json"}
_SPLIT_ENUMS = {
    "train": EvaluationSplit.TRAIN,
    "dev": EvaluationSplit.DEV,
    "heldout": EvaluationSplit.HELD_OUT,
}
_HELDOUT_PATH = Path("release-gate/heldout.json")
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
    """Train/dev evaluation cases injected into optimizer code."""

    optimizer_cases: tuple[EvaluationCase, ...]
    lock_digest: str


@dataclass(frozen=True)
class _PublicCorpusValidation:
    raw_optimizer_cases: dict[str, list[dict[str, object]]]
    optimizer_cases: dict[str, tuple[CorpusCase, ...]]
    sources_by_number: dict[int, dict[str, object]]
    lock: dict[str, object]
    heldout_manifest: list[dict[str, object]]
    lock_digest: str


def canonical_sha256(value: object) -> str:
    """Hash JSON using the corpus's stable sorted compact representation."""
    serialized = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    return sha256(serialized.encode("utf-8")).hexdigest()


def _raw_file_sha256(path: Path) -> str:
    try:
        return sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise CorpusValidationError(f"cannot read {path}: {error}") from error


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


def _load_optimizer_cases(
    corpus_dir: Path, split: str
) -> tuple[list[dict[str, object]], tuple[CorpusCase, ...]]:
    if split not in _OPTIMIZER_SPLIT_FILES:
        raise CorpusValidationError("only train and dev cases may be loaded by the public corpus")
    cases = _read_json(corpus_dir / _OPTIMIZER_SPLIT_FILES[split])
    if not isinstance(cases, list):
        raise CorpusValidationError(f"{_OPTIMIZER_SPLIT_FILES[split]} must contain a list")
    raw_cases: list[dict[str, object]] = []
    corpus_cases = []
    for case in cases:
        if not isinstance(case, dict):
            raise CorpusValidationError(f"{split} contains a non-object case")
        raw_cases.append(case)
        corpus_cases.append(_validate_case(case, split))
    return raw_cases, tuple(corpus_cases)


def _load_heldout_manifest(corpus_dir: Path) -> list[dict[str, object]]:
    manifest = _read_json(corpus_dir / "heldout-manifest.json")
    if not isinstance(manifest, dict) or not isinstance(manifest.get("cases"), list):
        raise CorpusValidationError("heldout-manifest.json must contain a cases list")
    cases = manifest["cases"]
    if len(cases) != _EXPECTED_SPLITS["heldout"]:
        raise CorpusValidationError("held-out manifest must contain exactly three cases")
    if not all(isinstance(case, dict) for case in cases):
        raise CorpusValidationError("held-out manifest contains a non-object case")
    return cases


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
    raw_cases: dict[str, list[dict[str, object]]],
    sources_by_number: dict[int, dict[str, object]],
) -> None:
    for cases in raw_cases.values():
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


def _validate_manifest_sources(
    manifest_cases: list[dict[str, object]],
    sources_by_number: dict[int, dict[str, object]],
) -> None:
    for case in manifest_cases:
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id.startswith("evoagentx-"):
            raise CorpusValidationError("held-out manifest contains an invalid id")
        try:
            number = int(case_id.removeprefix("evoagentx-"))
        except ValueError as error:
            raise CorpusValidationError("held-out manifest contains an invalid id") from error
        source = sources_by_number.get(number)
        if source is None or case.get("source_url") != source["url"]:
            raise CorpusValidationError("held-out manifest contains an invalid source URL")
        if case.get("resolution_evidence") != source["resolution_evidence_urls"]:
            raise CorpusValidationError(
                "held-out manifest resolution evidence does not match source"
            )


def _validate_lock(
    corpus_dir: Path,
    lock: object,
    sources_by_number: dict[int, dict[str, object]],
    raw_optimizer_cases: dict[str, list[dict[str, object]]],
    heldout_manifest: list[dict[str, object]],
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
    optimizer_cases = sorted(
        (case for cases in raw_optimizer_cases.values() for case in cases),
        key=lambda case: str(case["id"]),
    )
    if lock.get("optimizer_cases_sha256") != canonical_sha256(optimizer_cases):
        raise CorpusValidationError(
            "LOCK.json optimizer_cases_sha256 does not match optimizer cases"
        )
    if lock.get("heldout_content_sha256") != _raw_file_sha256(corpus_dir / _HELDOUT_PATH):
        raise CorpusValidationError(
            "LOCK.json heldout_content_sha256 does not match release corpus"
        )
    membership = {
        **{
            split: [str(case["id"]) for case in cases]
            for split, cases in raw_optimizer_cases.items()
        },
        "heldout": [str(case["id"]) for case in heldout_manifest],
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


def _validate_public_corpus(corpus_dir: Path) -> _PublicCorpusValidation:
    """Validate public inputs plus held-out metadata and raw-byte content digest only."""
    schema = _read_json(corpus_dir / "schema.json")
    if (
        not isinstance(schema, dict)
        or set(schema.get("required", [])) != _REQUIRED_CASE_FIELDS
        or schema.get("additionalProperties") is not False
    ):
        raise CorpusValidationError("schema.json must exactly describe the required case fields")
    raw_optimizer_cases: dict[str, list[dict[str, object]]] = {}
    optimizer_cases: dict[str, tuple[CorpusCase, ...]] = {}
    for split in _OPTIMIZER_SPLIT_FILES:
        raw_cases, cases = _load_optimizer_cases(corpus_dir, split)
        if len({case.id for case in cases}) != _EXPECTED_SPLITS[split]:
            raise CorpusValidationError(
                f"{split} split does not match its locked count or contains duplicate IDs"
            )
        raw_optimizer_cases[split] = raw_cases
        optimizer_cases[split] = cases
    public_ids = {case.id for cases in optimizer_cases.values() for case in cases}
    if len(public_ids) != sum(_EXPECTED_SPLITS[split] for split in _OPTIMIZER_SPLIT_FILES):
        raise CorpusValidationError("an issue appears in more than one split")
    heldout_manifest = _load_heldout_manifest(corpus_dir)
    heldout_ids = {str(case["id"]) for case in heldout_manifest if isinstance(case.get("id"), str)}
    if len(heldout_ids) != _EXPECTED_SPLITS["heldout"] or public_ids & heldout_ids:
        raise CorpusValidationError("held-out manifest has duplicate or public issue IDs")
    sources_by_number = _validate_sources(
        _read_json(corpus_dir / "sources.evoagentx-issues.json"), public_ids | heldout_ids
    )
    _validate_source_links(raw_optimizer_cases, sources_by_number)
    _validate_manifest_sources(heldout_manifest, sources_by_number)
    lock = _read_json(corpus_dir / "LOCK.json")
    lock_digest = _validate_lock(
        corpus_dir, lock, sources_by_number, raw_optimizer_cases, heldout_manifest
    )
    if not isinstance(lock, dict):
        raise CorpusValidationError("LOCK.json must contain an object")
    return _PublicCorpusValidation(
        raw_optimizer_cases=raw_optimizer_cases,
        optimizer_cases=optimizer_cases,
        sources_by_number=sources_by_number,
        lock=lock,
        heldout_manifest=heldout_manifest,
        lock_digest=lock_digest,
    )


def load_corpus(corpus_dir: Path, mission_id: str) -> CorpusBundle:
    """Load only train/dev cases for injection into optimizer code."""
    validated = _validate_public_corpus(corpus_dir)
    optimizer_cases = tuple(
        case.to_evaluation_case(mission_id)
        for split in _OPTIMIZER_SPLIT_FILES
        for case in validated.optimizer_cases[split]
    )
    return CorpusBundle(optimizer_cases=optimizer_cases, lock_digest=validated.lock_digest)
