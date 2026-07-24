"""Tests for the production, provenance-locked evaluation corpus loader."""

from __future__ import annotations

from pathlib import Path

import pytest

import evox_api.corpus as public_corpus
from evox_api.corpus.loader import CorpusValidationError
from evox_api.domain.contracts import EvaluationSplit
from evox_api.release.corpus_loader import load_release_cases

ROOT = Path(__file__).resolve().parents[4]


def test_load_corpus_converts_all_optimizer_cases_for_the_requested_mission() -> None:
    corpus = ROOT / "corpus"
    bundle = public_corpus.load_corpus(corpus, "demo-mission")
    release_cases = load_release_cases(corpus, "demo-mission")
    all_cases = bundle.optimizer_cases + release_cases

    assert len(bundle.optimizer_cases) == 12
    assert len(all_cases) == 15
    assert {case.mission_id for case in all_cases} == {"demo-mission"}
    assert {case.split for case in bundle.optimizer_cases} == {
        EvaluationSplit.TRAIN,
        EvaluationSplit.DEV,
    }
    assert len(bundle.lock_digest) == 64


def test_optimizer_loading_never_exports_heldout_cases_and_release_loading_returns_three() -> None:
    corpus = ROOT / "corpus"
    bundle = public_corpus.load_corpus(corpus, "demo-mission")
    release_cases = load_release_cases(corpus, "demo-mission")

    assert all(case.split is not EvaluationSplit.HELD_OUT for case in bundle.optimizer_cases)
    assert len(release_cases) == 3
    assert {case.split for case in release_cases} == {EvaluationSplit.HELD_OUT}


def test_public_corpus_loader_never_deserializes_the_heldout_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_read_json = public_corpus.loader._read_json

    def read_public_corpus_json(path: Path) -> object:
        if path.name == "heldout.json":
            pytest.fail("public corpus loader must not deserialize held-out cases")
        return original_read_json(path)

    monkeypatch.setattr(public_corpus.loader, "_read_json", read_public_corpus_json)

    bundle = public_corpus.load_corpus(ROOT / "corpus", "demo-mission")

    assert len(bundle.optimizer_cases) == 12
    assert not hasattr(public_corpus, "load_release_cases")


def test_release_loader_rejects_an_invalid_heldout_file(tmp_path: Path) -> None:
    corpus = ROOT / "corpus"
    copied = tmp_path / "corpus"
    copied.mkdir()
    for name in (
        "LOCK.json",
        "schema.json",
        "sources.evoagentx-issues.json",
        "heldout-manifest.json",
    ):
        (copied / name).write_text((corpus / name).read_text())
    for name in ("train.json", "dev.json"):
        (copied / name).write_text((corpus / name).read_text())
    (copied / "release-gate").mkdir()
    heldout = (corpus / "release-gate" / "heldout.json").read_text()
    (copied / "release-gate" / "heldout.json").write_text(
        heldout.replace("resolution_evidence", "bad_evidence", 1)
    )

    with pytest.raises(CorpusValidationError, match="heldout_content_sha256"):
        load_release_cases(copied, "demo-mission")
