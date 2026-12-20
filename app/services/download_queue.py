import asyncio

from redis import Redis
from rq import Queue
from rq.job import Job

QUEUE_NAME = "audio"


class DownloadQueueError(Exception):
    """Raised when the background queue cannot accept or cancel a job."""


class DownloadQueueFull(DownloadQueueError):
    """Raised when the configured queue capacity has been reached."""


class RQDownloadQueue:
    def __init__(
        self,
        redis_url: str,
        max_queue_size: int,
        job_timeout_seconds: int,
    ) -> None:
        self._connection = Redis.from_url(redis_url, decode_responses=True)
        self._queue = Queue(QUEUE_NAME, connection=self._connection)
        self._max_queue_size = max_queue_size
        self._job_timeout_seconds = job_timeout_seconds

    def _enqueue(self, job_id: str, recording: dict) -> None:
        if self._queue.count >= self._max_queue_size:
            raise DownloadQueueFull
        self._queue.enqueue(
            "app.workers.download.process_download_job",
            job_id,
            recording,
            job_id=job_id,
            job_timeout=self._job_timeout_seconds,
            result_ttl=600,
            failure_ttl=3600,
        )

    async def enqueue(self, job_id: str, recording: dict) -> None:
        try:
            await asyncio.to_thread(self._enqueue, job_id, recording)
        except DownloadQueueError:
            raise
        except Exception as exc:
            raise DownloadQueueError from exc

    def _cancel(self, job_id: str) -> bool:
        try:
            job = Job.fetch(job_id, connection=self._connection)
        except Exception:
            return False
        try:
            job.cancel()
            return True
        except Exception:
            return False

    async def cancel(self, job_id: str) -> bool:
        return await asyncio.to_thread(self._cancel, job_id)

    def close(self) -> None:
        self._connection.close()
