"""Tests for the production, provenance-locked evaluation corpus loader."""

from __future__ import annotations

from pathlib import Path

import pytest

import evox_api.corpus as public_corpus
from evox_api.corpus.loader import CorpusValidationError
from evox_api.domain.contracts import EvaluationSplit
from evox_api.release.corpus_loader import FilesystemReleaseCorpusSource, load_release_cases

ROOT = Path(__file__).resolve().parents[4]


def test_load_corpus_converts_all_optimizer_cases_for_the_requested_mission() -> None:
    corpus = ROOT / "corpus"
    bundle = public_corpus.load_corpus(corpus, "demo-mission")
    release_cases = load_release_cases(FilesystemReleaseCorpusSource(corpus), "demo-mission")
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
    release_cases = load_release_cases(FilesystemReleaseCorpusSource(corpus), "demo-mission")

    assert all(case.split is not EvaluationSplit.HELD_OUT for case in bundle.optimizer_cases)
    assert len(release_cases) == 3
    assert {case.split for case in release_cases} == {EvaluationSplit.HELD_OUT}


def test_public_corpus_loader_does_not_require_the_heldout_body_path(tmp_path: Path) -> None:
    source = ROOT / "corpus"
    public_only = tmp_path / "corpus"
    public_only.mkdir()
    for name in (
        "LOCK.json",
        "schema.json",
        "sources.evoagentx-issues.json",
        "heldout-manifest.json",
        "train.json",
        "dev.json",
    ):
        (public_only / name).write_text((source / name).read_text())

    bundle = public_corpus.load_corpus(public_only, "demo-mission")

    assert len(bundle.optimizer_cases) == 12
    assert not hasattr(public_corpus, "load_release_cases")
    assert set(bundle.__dataclass_fields__) == {"optimizer_cases", "lock_digest"}


def test_release_loader_requires_an_explicit_release_source_capability() -> None:
    with pytest.raises(TypeError, match="ReleaseCorpusSource"):
        load_release_cases(ROOT / "corpus", "demo-mission")  # type: ignore[arg-type]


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
        load_release_cases(FilesystemReleaseCorpusSource(copied), "demo-mission")
