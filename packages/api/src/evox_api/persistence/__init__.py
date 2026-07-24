"""Production AWS persistence adapters."""

from .aws import (
    AwsPersistence,
    AwsSettings,
    DynamoCandidateRepository,
    DynamoEvaluationRepository,
    DynamoJobRepository,
    DynamoMissionRepository,
    DynamoOutcomeRepository,
    DynamoReleaseRepository,
    DynamoSystemRepository,
    S3ArtifactStore,
)
from .errors import ConcurrencyConflict, PersistenceConfigurationError
from .local import (
    LocalArtifactStore,
    LocalCandidateRepository,
    LocalEvaluationRepository,
    LocalJobRepository,
    LocalMissionRepository,
    LocalOutcomeRepository,
    LocalReleaseRepository,
    LocalSettings,
    LocalStore,
    LocalSystemRepository,
)

__all__ = [
    "AwsPersistence",
    "AwsSettings",
    "ConcurrencyConflict",
    "DynamoCandidateRepository",
    "DynamoEvaluationRepository",
    "DynamoJobRepository",
    "DynamoMissionRepository",
    "DynamoOutcomeRepository",
    "DynamoReleaseRepository",
    "DynamoSystemRepository",
    "PersistenceConfigurationError",
    "S3ArtifactStore",
    "LocalArtifactStore",
    "LocalCandidateRepository",
    "LocalEvaluationRepository",
    "LocalJobRepository",
    "LocalMissionRepository",
    "LocalOutcomeRepository",
    "LocalReleaseRepository",
    "LocalSettings",
    "LocalStore",
    "LocalSystemRepository",
]
