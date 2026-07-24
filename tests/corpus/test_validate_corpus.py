"""Contract tests for the reviewed EvoAgentX issue corpus."""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import pytest

from scripts.validate_corpus import CorpusValidationError, load_optimizer_cases, validate_corpus

ROOT = Path(__file__).resolve().parents[2]


def _canonical_digest(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(payload.encode("utf-8")).hexdigest()


def test_corpus_is_valid_and_has_locked_split_counts() -> None:
    report = validate_corpus(ROOT / "corpus")

    assert report.split_counts == {"train": 8, "dev": 4, "heldout": 3}
    assert report.total_cases == 15


def test_sources_are_completed_non_pull_request_issues_and_match_the_lock() -> None:
    corpus = ROOT / "corpus"
    sources = json.loads((corpus / "sources.evoagentx-issues.json").read_text())
    lock = json.loads((corpus / "LOCK.json").read_text())

    assert len(sources["issues"]) == 15
    assert all(
        issue["state"] == "closed"
        and issue["state_reason"] == "completed"
        and "pull_request" not in issue
        for issue in sources["issues"]
    )
    assert lock["source_records_sha256"] == _canonical_digest(sources["issues"])


def test_curated_cases_have_dispositions_resolution_evidence_and_match_the_lock() -> None:
    corpus = ROOT / "corpus"
    lock = json.loads((corpus / "LOCK.json").read_text())
    cases_by_split = {
        "train": json.loads((corpus / "train.json").read_text()),
        "dev": json.loads((corpus / "dev.json").read_text()),
        "heldout": json.loads((corpus / "release-gate" / "heldout.json").read_text()),
    }
    cases = [case for split_cases in cases_by_split.values() for case in split_cases]

    assert {
        split: len({case["id"] for case in split_cases})
        for split, split_cases in cases_by_split.items()
    } == {
        "train": 8,
        "dev": 4,
        "heldout": 3,
    }
    assert len({case["id"] for case in cases}) == 15
    assert all(
        case["expected_action"]
        and case["expected_disposition"] in {"resolved", "unresolved", "escalate"}
        and case["resolution_evidence"]
        and all(url.startswith("https://") for url in case["resolution_evidence"])
        for case in cases
    )
    assert lock["curated_cases_sha256"] == _canonical_digest(
        sorted(cases, key=lambda case: case["id"])
    )
    assert lock["split_membership"] == {
        split: [case["id"] for case in split_cases] for split, split_cases in cases_by_split.items()
    }


def test_schema_matches_the_validator_contract() -> None:
    schema = json.loads((ROOT / "corpus" / "schema.json").read_text())

    assert schema["additionalProperties"] is False
    assert "source_url" in schema["required"]


def test_optimizer_loader_cannot_load_heldout_cases() -> None:
    corpus = ROOT / "corpus"

    assert len(load_optimizer_cases(corpus, "train")) == 8
    assert len(load_optimizer_cases(corpus, "dev")) == 4
    with pytest.raises(CorpusValidationError, match="held-out"):
        load_optimizer_cases(corpus, "heldout")


def test_rejects_cross_split_issue_leakage(tmp_path: Path) -> None:
    source = ROOT / "corpus"
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for name in (
        "LOCK.json",
        "schema.json",
        "sources.evoagentx-issues.json",
        "train.json",
        "heldout-manifest.json",
    ):
        (corpus / name).write_text((source / name).read_text())
    (corpus / "release-gate").mkdir()
    (corpus / "release-gate" / "heldout.json").write_text(
        (source / "release-gate" / "heldout.json").read_text()
    )
    dev = json.loads((source / "dev.json").read_text())
    dev[0] = json.loads((source / "train.json").read_text())[0]
    (corpus / "dev.json").write_text(json.dumps(dev))

    with pytest.raises(CorpusValidationError, match="appears in more than one split"):
        validate_corpus(corpus)


def test_rejects_non_issue_source_url(tmp_path: Path) -> None:
    corpus = ROOT / "corpus"
    case = json.loads((corpus / "train.json").read_text())[0]
    case["source_url"] = "https://github.com/EvoAgentX/EvoAgentX/pull/90"
    temporary = tmp_path / "corpus"
    temporary.mkdir()
    for name in (
        "LOCK.json",
        "schema.json",
        "sources.evoagentx-issues.json",
        "heldout-manifest.json",
    ):
        (temporary / name).write_text((corpus / name).read_text())
    (temporary / "train.json").write_text(json.dumps([case] * 8))
    (temporary / "dev.json").write_text(json.dumps(json.loads((corpus / "dev.json").read_text())))
    (temporary / "release-gate").mkdir()
    (temporary / "release-gate" / "heldout.json").write_text(
        (corpus / "release-gate" / "heldout.json").read_text()
    )

    with pytest.raises(CorpusValidationError, match="invalid EvoAgentX issue URL"):
        validate_corpus(temporary)
