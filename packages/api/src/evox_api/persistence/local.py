"""Durable SQLite and filesystem adapters for an explicitly configured local runtime."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Generic, TypeVar
from urllib.parse import unquote, urlparse

from pydantic import BaseModel

from evox_api.domain.contracts import (
    AgenticSystemSpec,
    CandidateReport,
    EvaluationCase,
    Job,
    JobStatus,
    MissionContract,
    ReleaseDecision,
    RunOutcome,
)

from .errors import ConcurrencyConflict, PersistenceConfigurationError

ModelT = TypeVar("ModelT", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class LocalSettings:
    database_path: Path
    evidence_dir: Path

    @classmethod
    def from_environment(cls, environment: Mapping[str, str] | None = None) -> LocalSettings:
        source = os.environ if environment is None else environment
        database_value = source.get("EVOX_LOCAL_DATABASE_PATH", "")
        evidence_value = source.get("EVOX_LOCAL_EVIDENCE_DIR", "")
        missing = [
            name
            for name, value in (
                ("EVOX_LOCAL_DATABASE_PATH", database_value),
                ("EVOX_LOCAL_EVIDENCE_DIR", evidence_value),
            )
            if not value.strip()
        ]
        if missing:
            raise PersistenceConfigurationError(
                f"Missing required local configuration: {', '.join(missing)}"
            )
        database_path = Path(database_value)
        evidence_dir = Path(evidence_value)
        if not database_path.is_absolute() or not evidence_dir.is_absolute():
            raise PersistenceConfigurationError(
                "EVOX_LOCAL_DATABASE_PATH and EVOX_LOCAL_EVIDENCE_DIR must be absolute paths."
            )
        return cls(database_path=database_path, evidence_dir=evidence_dir)


class LocalModelRepository(Generic[ModelT]):
    def __init__(self, store: LocalStore, *, entity_type: str, model_type: type[ModelT]) -> None:
        self._store = store
        self._entity_type = entity_type
        self._model_type = model_type

    async def get(self, identifier: str) -> ModelT | None:
        row = self._store.connection.execute(
            "SELECT payload FROM entities WHERE entity_type = ? AND id = ?",
            (self._entity_type, identifier),
        ).fetchone()
        return None if row is None else self._model_type.model_validate_json(row["payload"])

    async def save(self, model: ModelT) -> None:
        identifier = str(model.id)
        now = _timestamp()
        try:
            self._store.connection.execute(
                """
                INSERT INTO entities (entity_type, id, payload, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (self._entity_type, identifier, _canonical_json(model), now, now),
            )
        except sqlite3.IntegrityError as error:
            raise ConcurrencyConflict(
                f"{self._entity_type} {identifier} already exists."
            ) from error


class LocalMissionRepository(LocalModelRepository[MissionContract]):
    def __init__(self, store: LocalStore) -> None:
        super().__init__(store, entity_type="mission", model_type=MissionContract)


class LocalSystemRepository(LocalModelRepository[AgenticSystemSpec]):
    def __init__(self, store: LocalStore) -> None:
        super().__init__(store, entity_type="system", model_type=AgenticSystemSpec)


class LocalCandidateRepository(LocalModelRepository[CandidateReport]):
    def __init__(self, store: LocalStore) -> None:
        super().__init__(store, entity_type="candidate", model_type=CandidateReport)


class LocalOutcomeRepository(LocalModelRepository[RunOutcome]):
    def __init__(self, store: LocalStore) -> None:
        super().__init__(store, entity_type="outcome", model_type=RunOutcome)


class LocalReleaseRepository(LocalModelRepository[ReleaseDecision]):
    def __init__(self, store: LocalStore) -> None:
        super().__init__(store, entity_type="release", model_type=ReleaseDecision)


class LocalEvaluationRepository:
    def __init__(self, store: LocalStore) -> None:
        self._store = store

    async def list_for_mission(self, mission_id: str) -> tuple[EvaluationCase, ...]:
        rows = self._store.connection.execute(
            """
            SELECT payload FROM evaluations
            WHERE mission_id = ?
            ORDER BY id ASC
            """,
            (mission_id,),
        ).fetchall()
        return tuple(EvaluationCase.model_validate_json(row["payload"]) for row in rows)

    async def save(self, evaluation: EvaluationCase) -> None:
        now = _timestamp()
        try:
            self._store.connection.execute(
                """
                INSERT INTO evaluations (id, mission_id, payload, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (evaluation.id, evaluation.mission_id, _canonical_json(evaluation), now, now),
            )
        except sqlite3.IntegrityError as error:
            raise ConcurrencyConflict(f"evaluation {evaluation.id} already exists.") from error


class LocalJobRepository:
    def __init__(self, store: LocalStore) -> None:
        self._store = store

    async def get(self, job_id: str) -> Job | None:
        row = self._store.connection.execute(
            "SELECT payload FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
        return None if row is None else Job.model_validate_json(row["payload"])

    async def save(self, job: Job) -> None:
        try:
            self._store.connection.execute(
                """
                INSERT INTO jobs (
                    model_type, id, payload, status, command, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "job",
                    job.id,
                    _canonical_json(job),
                    job.status.value,
                    _canonical_json(job.command),
                    job.created_at.isoformat(),
                    job.updated_at.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as error:
            raise ConcurrencyConflict(f"Job {job.id} was already created.") from error

    async def compare_and_set(self, job: Job, *, expected_status: JobStatus) -> None:
        with self._store.transaction():
            cursor = self._store.connection.execute(
                """
                UPDATE jobs
                SET payload = ?, status = ?, command = ?, updated_at = ?
                WHERE id = ? AND status = ?
                """,
                (
                    _canonical_json(job),
                    job.status.value,
                    _canonical_json(job.command),
                    job.updated_at.isoformat(),
                    job.id,
                    expected_status.value,
                ),
            )
            if cursor.rowcount != 1:
                raise ConcurrencyConflict(
                    f"Job {job.id} was not {expected_status.value} when claimed."
                )

    async def next_queued_id(self) -> str | None:
        row = self._store.connection.execute(
            "SELECT id FROM jobs WHERE status = ? ORDER BY created_at, id LIMIT 1",
            (JobStatus.QUEUED.value,),
        ).fetchone()
        return None if row is None else str(row["id"])


class LocalArtifactStore:
    def __init__(self, evidence_dir: Path) -> None:
        if not evidence_dir.is_absolute():
            raise PersistenceConfigurationError("The local evidence directory must be absolute.")
        self._evidence_dir = evidence_dir.resolve()
        self._evidence_dir.mkdir(parents=True, exist_ok=True)

    async def put_json(self, key: str, document: Mapping[str, Any]) -> str:
        destination = self._destination(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as temporary:
                temporary.write(json.dumps(document, sort_keys=True, separators=(",", ":")))
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_name, destination)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)
        return destination.as_uri()

    async def get_json(self, reference: str) -> dict[str, Any]:
        parsed = urlparse(reference)
        if parsed.scheme != "file" or parsed.netloc:
            raise ValueError("Artifact reference must be a local file URI.")
        try:
            path = Path(unquote(parsed.path)).resolve(strict=True)
        except OSError as error:
            raise ValueError("Artifact reference does not resolve to a local file.") from error
        if not path.is_relative_to(self._evidence_dir):
            raise ValueError("Artifact reference is outside the configured evidence directory.")
        return json.loads(path.read_text(encoding="utf-8"))

    def _destination(self, key: str) -> Path:
        parts = PurePosixPath(key).parts
        if not key or key.startswith("/") or ".." in parts or "\\" in key:
            raise ValueError("Artifact keys must be non-empty relative paths without traversal.")
        destination = (self._evidence_dir / Path(*parts)).resolve()
        if not destination.is_relative_to(self._evidence_dir):
            raise ValueError("Artifact keys must remain under the evidence directory.")
        return destination


class LocalStore:
    """A real local persistence composition root backed by SQLite and filesystem evidence."""

    def __init__(self, settings: LocalSettings) -> None:
        if not settings.database_path.is_absolute() or not settings.evidence_dir.is_absolute():
            raise PersistenceConfigurationError("Local persistence paths must be absolute.")
        settings.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.settings = settings
        self.connection = sqlite3.connect(
            settings.database_path, isolation_level=None, check_same_thread=False
        )
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA busy_timeout = 5000")
        self._initialize_schema()
        self.missions = LocalMissionRepository(self)
        self.systems = LocalSystemRepository(self)
        self.evaluations = LocalEvaluationRepository(self)
        self.outcomes = LocalOutcomeRepository(self)
        self.candidates = LocalCandidateRepository(self)
        self.releases = LocalReleaseRepository(self)
        self.jobs = LocalJobRepository(self)
        self.artifacts = LocalArtifactStore(settings.evidence_dir)

    def close(self) -> None:
        self.connection.close()

    def transaction(self) -> _Transaction:
        return _Transaction(self.connection)

    def ready(self) -> bool:
        try:
            self.connection.execute("SELECT 1").fetchone()
        except sqlite3.Error:
            return False
        return True

    def _initialize_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS entities (
                entity_type TEXT NOT NULL,
                id TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (entity_type, id)
            );
            CREATE TABLE IF NOT EXISTS evaluations (
                id TEXT PRIMARY KEY,
                mission_id TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS jobs (
                model_type TEXT NOT NULL,
                id TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                status TEXT NOT NULL,
                command TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS jobs_queued_idx ON jobs (status, created_at, id);
            """
        )


class _Transaction:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def __enter__(self) -> None:
        self._connection.execute("BEGIN IMMEDIATE")

    def __exit__(self, exception_type: object, exception: object, traceback: object) -> None:
        if exception_type is None:
            self._connection.execute("COMMIT")
        else:
            self._connection.execute("ROLLBACK")


def _canonical_json(model: BaseModel) -> str:
    return json.dumps(model.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))


def _timestamp() -> str:
    return datetime.now().astimezone().isoformat()
