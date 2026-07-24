from __future__ import annotations

import asyncio
import os

from evox_api.persistence import AwsPersistence, DynamoJobRepository, LocalSettings, LocalStore
from evox_api.persistence.errors import PersistenceConfigurationError

from .dispatcher import JobDispatcher
from .local import LocalJobQueue, LocalJobWorker
from .queue import SqsWorker


async def run_worker() -> None:
    runtime_mode = os.environ.get("EVOX_RUNTIME_MODE")
    if runtime_mode == "local":
        store = LocalStore(LocalSettings.from_environment())
        worker: LocalJobWorker | SqsWorker = LocalJobWorker(LocalJobQueue(store.jobs), {})
    elif runtime_mode == "aws":
        aws = AwsPersistence.from_environment()
        jobs = DynamoJobRepository(aws.dynamodb_table)
        dispatcher = JobDispatcher(jobs, {})
        worker = SqsWorker(
            aws.sqs_client,
            queue_url=aws.settings.jobs_queue_url,
            dispatcher=dispatcher,
        )
    else:
        raise PersistenceConfigurationError("EVOX_RUNTIME_MODE must be either 'local' or 'aws'.")
    while True:
        await worker.process_once()


def main() -> None:
    asyncio.run(run_worker())
