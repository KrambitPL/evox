"""Validate the locked, provenance-rich EvoAgentX issue evaluation corpus."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from evox_api.corpus.loader import CorpusValidationError, load_corpus
from evox_api.release.corpus_loader import FilesystemReleaseCorpusSource, load_release_cases

OPTIMIZER_SPLITS = frozenset({"train", "dev"})


@dataclass(frozen=True)
class CorpusReport:
    total_cases: int
    split_counts: dict[str, int]


def validate_corpus(corpus_dir: Path) -> CorpusReport:
    """Validate all corpus files, including the release-gated held-out split."""
    bundle = load_corpus(corpus_dir, "corpus-validation")
    release_cases = load_release_cases(
        FilesystemReleaseCorpusSource(corpus_dir), "corpus-validation"
    )
    split_counts = {
        "train": sum(case.split.value == "train" for case in bundle.optimizer_cases),
        "dev": sum(case.split.value == "dev" for case in bundle.optimizer_cases),
        "heldout": len(release_cases),
    }
    return CorpusReport(
        total_cases=len(bundle.optimizer_cases) + len(release_cases), split_counts=split_counts
    )


def load_optimizer_cases(corpus_dir: Path, split: str) -> list[dict[str, object]]:
    """Load only optimizer-visible raw cases; held-out cases remain release-gated."""
    if split not in OPTIMIZER_SPLITS:
        raise CorpusValidationError(
            "held-out cases are release-gated and cannot be loaded by optimizer code"
        )
    load_corpus(corpus_dir, "corpus-validation")
    cases = json.loads((corpus_dir / f"{split}.json").read_text(encoding="utf-8"))
    if not isinstance(cases, list):
        raise CorpusValidationError(f"{split}.json must contain a list")
    return cases


if __name__ == "__main__":
    report = validate_corpus(Path(__file__).resolve().parents[1] / "corpus")
    print(f"validated {report.total_cases} completed cases: {report.split_counts}")
