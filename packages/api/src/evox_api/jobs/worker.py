from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping

from evox_api.domain.contracts import JobType
from evox_api.persistence import AwsPersistence, DynamoJobRepository, LocalSettings, LocalStore
from evox_api.persistence.errors import PersistenceConfigurationError

from .dispatcher import JobDispatcher, JobHandler, has_complete_handler_registry
from .local import LocalJobQueue, LocalJobWorker
from .queue import SqsWorker

_INITIAL_IDLE_WAIT_SECONDS = 0.05
_MAX_IDLE_WAIT_SECONDS = 1.0


async def run_worker(handlers: Mapping[JobType, JobHandler] | None = None) -> None:
    handler_registry = _require_handler_registry(handlers)
    runtime_mode = os.environ.get("EVOX_RUNTIME_MODE")
    if runtime_mode == "local":
        store = LocalStore(LocalSettings.from_environment())
        worker: LocalJobWorker | SqsWorker = LocalJobWorker(
            LocalJobQueue(store.jobs), store.jobs, handler_registry
        )
    elif runtime_mode == "aws":
        aws = AwsPersistence.from_environment()
        jobs = DynamoJobRepository(aws.dynamodb_table)
        dispatcher = JobDispatcher(jobs, handler_registry)
        worker = SqsWorker(
            aws.sqs_client,
            queue_url=aws.settings.jobs_queue_url,
            dispatcher=dispatcher,
        )
    else:
        raise PersistenceConfigurationError("EVOX_RUNTIME_MODE must be either 'local' or 'aws'.")
    await run_worker_loop(worker)


async def run_worker_loop(
    worker: LocalJobWorker | SqsWorker,
    *,
    idle_sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    idle_wait = _INITIAL_IDLE_WAIT_SECONDS
    while True:
        processed = await worker.process_once()
        if processed:
            idle_wait = _INITIAL_IDLE_WAIT_SECONDS
            continue
        await idle_sleep(idle_wait)
        idle_wait = min(idle_wait * 2, _MAX_IDLE_WAIT_SECONDS)


def _require_handler_registry(
    handlers: Mapping[JobType, JobHandler] | None,
) -> dict[JobType, JobHandler]:
    registry = dict(handlers or {})
    if not has_complete_handler_registry(registry):
        raise PersistenceConfigurationError(
            "The worker handler registry must cover all published job types."
        )
    return registry


def main() -> None:
    asyncio.run(run_worker())
