from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import get_type_hints

import pytest
from fastapi.testclient import TestClient

from evox_api.domain.contracts import (
    AgenticSystemSpec,
    BudgetPolicy,
    Capability,
    EvaluationDatasets,
    HitlPolicy,
    Job,
    JobCommand,
    JobStatus,
    JobType,
    MissionContract,
    MutableField,
    SystemNode,
    immutable_policy_digest,
)
from evox_api.jobs.local import LocalJobQueue, LocalJobWorker
from evox_api.jobs.worker import _require_handler_registry, run_worker_loop
from evox_api.main import build_runtime_from_environment, create_app
from evox_api.persistence.errors import PersistenceConfigurationError
from evox_api.persistence.local import LocalSettings, LocalStore


def mission() -> MissionContract:
    return MissionContract(
        id="mission_local_runtime",
        objective="Persist local lifecycle control-plane state.",
        success_criteria=("State remains available after restart.",),
        allowed_capabilities=frozenset({Capability.MODEL_INFERENCE}),
        hard_constraints=("Never modify immutable policy.",),
        budgets=BudgetPolicy(max_cost_usd=1, max_latency_ms=10_000, max_model_calls=2),
        evaluation_datasets=EvaluationDatasets(
            train_ref="corpus/train.json",
            dev_ref="corpus/dev.json",
            held_out_ref="corpus/release-gate/heldout.json",
        ),
        hitl_policy=HitlPolicy(required_for_escalation=True, owner_review_required=True),
    )


def system(frozen_mission: MissionContract) -> AgenticSystemSpec:
    return AgenticSystemSpec(
        id="system_local_runtime_v1",
        mission_id=frozen_mission.id,
        version=1,
        nodes=(SystemNode(id="solve", kind="model"),),
        edges=(),
        models={"solve": "pioneer"},
        prompts={"solve": "Resolve the issue."},
        capability_bindings={"solve": frozenset({Capability.MODEL_INFERENCE})},
        mutable_fields=frozenset({MutableField.PROMPTS}),
        immutable_policy_digest=immutable_policy_digest(frozen_mission),
    )


def job() -> Job:
    timestamp = datetime(2026, 7, 25, tzinfo=UTC)
    return Job(
        id="job-local-runtime-001",
        type=JobType.RUN,
        command=JobCommand(subject_id="system_local_runtime_v1", input_text="Resolve issue 123."),
        status=JobStatus.QUEUED,
        created_at=timestamp,
        updated_at=timestamp,
        result_ref=None,
        failure=None,
    )


def settings(tmp_path: Path) -> LocalSettings:
    return LocalSettings(
        database_path=tmp_path / "evox.sqlite3", evidence_dir=tmp_path / "evidence"
    )


def test_local_store_round_trips_frozen_models_across_restart(tmp_path: Path) -> None:
    async def scenario() -> None:
        configured = settings(tmp_path)
        frozen_mission = mission()
        frozen_system = system(frozen_mission)
        queued = job()
        first = LocalStore(configured)
        await first.missions.save(frozen_mission)
        await first.systems.save(frozen_system)
        await first.jobs.save(queued)
        first.close()

        second = LocalStore(configured)
        assert await second.missions.get(frozen_mission.id) == frozen_mission
        assert await second.systems.get(frozen_system.id) == frozen_system
        assert await second.jobs.get(queued.id) == queued
        second.close()

    asyncio.run(scenario())


def test_local_worker_claims_once_and_completion_survives_restart(tmp_path: Path) -> None:
    async def handler(running: Job) -> str:
        assert running.command.input_text == "Resolve issue 123."
        return "file:///evidence/results/job-local-runtime-001.json"

    async def scenario() -> None:
        configured = settings(tmp_path)
        first = LocalStore(configured)
        await first.jobs.save(job())
        queue = LocalJobQueue(first.jobs)
        await queue.enqueue(job())
        worker = LocalJobWorker(queue, first.jobs, {JobType.RUN: handler})
        assert await worker.process_once() == 1
        first.close()

        second = LocalStore(configured)
        restarted = LocalJobWorker(LocalJobQueue(second.jobs), second.jobs, {JobType.RUN: handler})
        assert await restarted.process_once() == 0
        completed = await second.jobs.get("job-local-runtime-001")
        assert completed is not None
        assert completed.status is JobStatus.SUCCEEDED
        assert completed.result_ref == "file:///evidence/results/job-local-runtime-001.json"
        second.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("mode", [None, "unknown"])
def test_runtime_mode_is_required_and_explicit(mode: str | None) -> None:
    environment = {} if mode is None else {"EVOX_RUNTIME_MODE": mode}

    with pytest.raises(PersistenceConfigurationError, match="EVOX_RUNTIME_MODE"):
        build_runtime_from_environment(environment)


def test_local_runtime_requires_configuration() -> None:
    with pytest.raises(PersistenceConfigurationError, match="EVOX_LOCAL_DATABASE_PATH"):
        build_runtime_from_environment({"EVOX_RUNTIME_MODE": "local"})


def test_local_runtime_requires_absolute_paths() -> None:
    environment = {
        "EVOX_RUNTIME_MODE": "local",
        "EVOX_LOCAL_DATABASE_PATH": "relative.sqlite3",
        "EVOX_LOCAL_EVIDENCE_DIR": "relative-evidence",
    }
    with pytest.raises(PersistenceConfigurationError, match="absolute"):
        build_runtime_from_environment(environment)


def test_aws_runtime_still_requires_aws_inputs() -> None:
    with pytest.raises(PersistenceConfigurationError, match="EVOX_AWS_REGION"):
        build_runtime_from_environment({"EVOX_RUNTIME_MODE": "aws"})


def test_readyz_reports_only_a_configured_ready_runtime(tmp_path: Path) -> None:
    environment = {
        "EVOX_RUNTIME_MODE": "local",
        "EVOX_LOCAL_DATABASE_PATH": str(tmp_path / "evox.sqlite3"),
        "EVOX_LOCAL_EVIDENCE_DIR": str(tmp_path / "evidence"),
    }
    unhandled_runtime = build_runtime_from_environment(environment)

    assert TestClient(create_app(unhandled_runtime)).get("/readyz").status_code == 503

    async def run_handler(_: Job) -> str:
        return "file:///evidence/result.json"

    partially_handled_runtime = build_runtime_from_environment(
        environment,
        handlers={JobType.RUN: run_handler},
    )

    assert TestClient(create_app(partially_handled_runtime)).get("/readyz").status_code == 503
    with pytest.raises(PersistenceConfigurationError, match="all published job types"):
        _require_handler_registry({JobType.RUN: run_handler})

    complete_handlers = {job_type: run_handler for job_type in JobType}
    runtime = build_runtime_from_environment(environment, handlers=complete_handlers)

    assert _require_handler_registry(complete_handlers) == complete_handlers
    response = TestClient(create_app(runtime)).get("/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_local_artifacts_round_trip_uri_escaped_evidence_paths(tmp_path: Path) -> None:
    async def scenario() -> None:
        store = LocalStore(settings(tmp_path))
        reference = await store.artifacts.put_json(
            "evidence with spaces/result #1.json", {"score": 1}
        )

        assert "%20" in reference
        assert "%23" in reference
        assert await store.artifacts.get_json(reference) == {"score": 1}
        store.close()

    asyncio.run(scenario())


def test_local_queue_and_worker_compose_through_typed_jobs() -> None:
    assert get_type_hints(LocalJobQueue.enqueue)["job"] is Job


def test_worker_loop_backs_off_only_when_the_queue_is_idle() -> None:
    class StopWorkerLoop(Exception):
        pass

    class Worker:
        def __init__(self) -> None:
            self.results = iter((0, 0, 1))

        async def process_once(self) -> int:
            try:
                return next(self.results)
            except StopIteration as error:
                raise StopWorkerLoop from error

    waits: list[float] = []

    async def idle_sleep(delay: float) -> None:
        waits.append(delay)

    async def scenario() -> None:
        with pytest.raises(StopWorkerLoop):
            await run_worker_loop(Worker(), idle_sleep=idle_sleep)

    asyncio.run(scenario())

    assert waits == [0.05, 0.1]
