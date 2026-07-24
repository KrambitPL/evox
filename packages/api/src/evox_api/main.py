from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse

from evox_api.domain.contracts import (
    CandidateReport,
    Job,
    JobCommand,
    JobStatus,
    JobType,
    MissionContract,
    RunOutcome,
)
from evox_api.domain.errors import DomainError, ImmutablePolicyViolation, IntegrationUnavailable
from evox_api.integrations import integration_health
from evox_api.jobs.dispatcher import JobHandler, has_complete_handler_registry
from evox_api.jobs.local import LocalJobQueue
from evox_api.jobs.queue import SqsJobQueue
from evox_api.persistence import (
    AwsPersistence,
    DynamoCandidateRepository,
    DynamoEvaluationRepository,
    DynamoJobRepository,
    DynamoMissionRepository,
    DynamoOutcomeRepository,
    DynamoReleaseRepository,
    DynamoSystemRepository,
    LocalSettings,
    LocalStore,
)
from evox_api.persistence.errors import PersistenceConfigurationError
from evox_api.ports.repositories import (
    CandidateRepository,
    EvaluationRepository,
    JobRepository,
    MissionRepository,
    OutcomeRepository,
    QueueBoundary,
    ReleaseRepository,
    SystemRepository,
)

IntegrationHealth = Callable[[], Awaitable[dict[str, Any]]]
ReadinessCheck = Callable[[], bool]


def _not_ready() -> bool:
    return False


@dataclass(frozen=True, slots=True)
class ApplicationRuntime:
    missions: MissionRepository
    jobs: JobRepository
    candidates: CandidateRepository
    queue: QueueBoundary
    integration_health: IntegrationHealth
    systems: SystemRepository | None = None
    outcomes: OutcomeRepository | None = None
    releases: ReleaseRepository | None = None
    evaluations: EvaluationRepository | None = None
    persistence_ready: ReadinessCheck = field(default=_not_ready)
    worker_ready: ReadinessCheck = field(default=_not_ready)
    corpus_ready: ReadinessCheck = field(default=_not_ready)
    runtime_configured: bool = False

    def ready(self) -> bool:
        return (
            self.runtime_configured
            and self.persistence_ready()
            and self.worker_ready()
            and self.corpus_ready()
        )


def build_runtime() -> ApplicationRuntime:
    return build_runtime_from_environment()


def build_runtime_from_environment(
    environment: Mapping[str, str] | None = None,
    *,
    handlers: Mapping[JobType, JobHandler] | None = None,
) -> ApplicationRuntime:
    source = os.environ if environment is None else environment
    handler_registry = dict(handlers or {})
    runtime_mode = source.get("EVOX_RUNTIME_MODE")
    if runtime_mode == "local":
        store = LocalStore(LocalSettings.from_environment(source))
        return ApplicationRuntime(
            missions=store.missions,
            jobs=store.jobs,
            candidates=store.candidates,
            queue=LocalJobQueue(store.jobs),
            integration_health=integration_health,
            systems=store.systems,
            outcomes=store.outcomes,
            releases=store.releases,
            evaluations=store.evaluations,
            persistence_ready=store.ready,
            worker_ready=lambda: has_complete_handler_registry(handler_registry),
            corpus_ready=_corpus_lock_ready,
            runtime_configured=True,
        )
    if runtime_mode == "aws":
        aws = AwsPersistence.from_environment(source)
        return ApplicationRuntime(
            missions=DynamoMissionRepository(aws.dynamodb_table),
            jobs=DynamoJobRepository(aws.dynamodb_table),
            candidates=DynamoCandidateRepository(aws.dynamodb_table),
            queue=SqsJobQueue(aws.sqs_client, queue_url=aws.settings.jobs_queue_url),
            integration_health=integration_health,
            systems=DynamoSystemRepository(aws.dynamodb_table),
            outcomes=DynamoOutcomeRepository(aws.dynamodb_table),
            releases=DynamoReleaseRepository(aws.dynamodb_table),
            evaluations=DynamoEvaluationRepository(aws.dynamodb_table),
            persistence_ready=lambda: True,
            worker_ready=lambda: has_complete_handler_registry(handler_registry),
            corpus_ready=_corpus_lock_ready,
            runtime_configured=True,
        )
    raise PersistenceConfigurationError("EVOX_RUNTIME_MODE must be either 'local' or 'aws'.")


def create_app(runtime: ApplicationRuntime | None = None) -> FastAPI:
    app = FastAPI(title="Evox API", version="0.1.0")
    app.add_exception_handler(DomainError, domain_error_response)
    configured_runtime = runtime

    def require_runtime() -> ApplicationRuntime:
        nonlocal configured_runtime
        if configured_runtime is None:
            try:
                configured_runtime = build_runtime()
            except PersistenceConfigurationError:
                unavailable("persistence")
        return configured_runtime

    async def enqueue(job_type: JobType, subject_id: str, input_text: str | None = None) -> Job:
        now = datetime.now(tz=UTC)
        job = Job(
            id=f"job-{uuid4().hex}",
            type=job_type,
            command=JobCommand(subject_id=subject_id, input_text=input_text),
            status=JobStatus.QUEUED,
            created_at=now,
            updated_at=now,
            result_ref=None,
            failure=None,
        )
        services = require_runtime()
        await services.jobs.save(job)
        await services.queue.enqueue(job)
        return job

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        return {"status": "ready"}

    @app.get("/readyz", include_in_schema=False)
    async def readyz() -> dict[str, str]:
        if configured_runtime is None or not configured_runtime.ready():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Not ready."
            )
        return {"status": "ready"}

    @app.post("/v1/missions", response_model=MissionContract, status_code=status.HTTP_201_CREATED)
    async def create_mission(mission: MissionContract) -> MissionContract:
        await require_runtime().missions.save(mission)
        return mission

    @app.get("/v1/missions/{id}", response_model=MissionContract)
    async def get_mission(id: str) -> MissionContract:
        mission = await require_runtime().missions.get(id)
        if mission is None:
            raise HTTPException(status_code=404, detail="Mission not found.")
        return mission

    @app.post("/v1/missions/{id}/forge", response_model=Job, status_code=status.HTTP_202_ACCEPTED)
    async def forge_mission(id: str) -> Job:
        if await require_runtime().missions.get(id) is None:
            raise HTTPException(status_code=404, detail="Mission not found.")
        return await enqueue(JobType.FORGE, id)

    @app.post("/v1/systems/{id}/runs", response_model=Job, status_code=status.HTTP_202_ACCEPTED)
    async def run_system(id: str, input_text: str) -> Job:
        return await enqueue(JobType.RUN, id, input_text)

    @app.post(
        "/v1/systems/{id}/evaluations", response_model=Job, status_code=status.HTTP_202_ACCEPTED
    )
    async def evaluate_system(id: str) -> Job:
        return await enqueue(JobType.EVALUATION, id)

    @app.post(
        "/v1/systems/{id}/evolutions", response_model=Job, status_code=status.HTTP_202_ACCEPTED
    )
    async def evolve_system(id: str) -> Job:
        return await enqueue(JobType.EVOLUTION, id)

    @app.get("/v1/jobs/{id}", response_model=Job)
    async def get_job(id: str) -> Job:
        job = await require_runtime().jobs.get(id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        return job

    @app.get("/v1/candidates/{id}", response_model=CandidateReport)
    async def get_candidate(id: str) -> CandidateReport:
        candidate = await require_runtime().candidates.get(id)
        if candidate is None:
            raise HTTPException(status_code=404, detail="Candidate not found.")
        return candidate

    @app.post(
        "/v1/candidates/{id}/promote", response_model=Job, status_code=status.HTTP_202_ACCEPTED
    )
    async def promote_candidate(id: str) -> Job:
        return await enqueue(JobType.PROMOTION, id)

    @app.post(
        "/v1/releases/{id}/rollback", response_model=Job, status_code=status.HTTP_202_ACCEPTED
    )
    async def rollback_release(id: str) -> Job:
        return await enqueue(JobType.ROLLBACK, id)

    @app.post("/v1/runs/{id}/feedback", response_model=RunOutcome)
    async def submit_feedback(id: str, feedback: str) -> RunOutcome:
        del id, feedback
        unavailable("outcome persistence")

    @app.get("/v1/integrations/health", response_model=dict[str, Any])
    async def integrations_health() -> dict[str, Any]:
        if configured_runtime is None:
            return await integration_health()
        return await configured_runtime.integration_health()

    return app


async def domain_error_response(_: Request, error: DomainError) -> JSONResponse:
    response_status = (
        status.HTTP_409_CONFLICT
        if isinstance(error, ImmutablePolicyViolation)
        else status.HTTP_503_SERVICE_UNAVAILABLE
    )
    return JSONResponse(
        status_code=response_status,
        content=error.payload().model_dump(mode="json"),
    )


def unavailable(integration: str) -> NoReturn:
    raise IntegrationUnavailable(integration)


def _corpus_lock_ready() -> bool:
    corpus_lock = Path(__file__).resolve().parents[4] / "corpus" / "LOCK.json"
    return corpus_lock.is_file()


app = create_app()
