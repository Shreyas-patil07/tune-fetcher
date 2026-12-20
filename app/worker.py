import importlib.util
import logging
import shutil

from redis import Redis
from rq import Queue, Worker

from app.core.config import get_settings

logger = logging.getLogger("tune_fetcher.worker")
QUEUE_NAME = "audio"


def verify_media_runtime() -> None:
    missing = [tool for tool in ("ffmpeg", "ffprobe", "node") if shutil.which(tool) is None]
    if importlib.util.find_spec("yt_dlp") is None:
        missing.append("yt-dlp Python package")
    if missing:
        raise RuntimeError(f"Media runtime is incomplete: {', '.join(missing)}")


def main() -> None:
    settings = get_settings()
    if not settings.redis_url:
        raise RuntimeError("REDIS_URL must be configured before starting the worker.")

    verify_media_runtime()
    connection = Redis.from_url(settings.redis_url)
    queue = Queue(QUEUE_NAME, connection=connection)
    worker = Worker([queue], connection=connection)

    logger.info("Starting Tune Fetcher worker", extra={"queue": QUEUE_NAME})
    try:
        worker.work()
    finally:
        connection.close()


if __name__ == "__main__":
    logging.basicConfig(level=get_settings().log_level.upper())
    main()
