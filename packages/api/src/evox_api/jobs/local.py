"""Durable local job queue and worker backed by the SQLite job repository."""

from __future__ import annotations

from collections.abc import Mapping

from evox_api.domain.contracts import JobType
from evox_api.persistence.errors import ConcurrencyConflict
from evox_api.persistence.local import LocalJobRepository

from .dispatcher import JobDispatcher, JobHandler


class LocalJobQueue:
    def __init__(self, repository: LocalJobRepository) -> None:
        self._repository = repository

    async def enqueue(self, job: object) -> None:
        job_id = getattr(job, "id", None)
        if not isinstance(job_id, str) or await self._repository.get(job_id) is None:
            raise LookupError("A local queue can only enqueue a persisted job.")

    async def next_job_id(self) -> str | None:
        return await self._repository.next_queued_id()


class LocalJobWorker:
    def __init__(self, queue: LocalJobQueue, handlers: Mapping[JobType, JobHandler]) -> None:
        self._queue = queue
        self._dispatcher = JobDispatcher(queue._repository, handlers)

    async def process_once(self) -> int:
        job_id = await self._queue.next_job_id()
        if job_id is None:
            return 0
        try:
            await self._dispatcher.dispatch(job_id)
        except ConcurrencyConflict:
            return 0
        return 1
