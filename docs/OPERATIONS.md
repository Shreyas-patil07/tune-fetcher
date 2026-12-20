# Operations and Deployment

**Status:** Local API/worker/Redis Compose topology and Phase 3 extraction runtime are implemented. Remote deployment, R2 storage and production cleanup are not configured.

## 1. Deployment topology

Production deploys these independent services:

| Service | Runtime | Role |
|---|---|---|
| Tune Fetcher API | Docker container, Python 3.12 | HTTP API and OMMR orchestration |
| Tune Fetcher worker | Same image, separate process | RQ jobs, yt-dlp and FFmpeg |
| Redis | Managed Redis or protected private instance | RQ queue and transient state |
| Artifact storage | Private Cloudflare R2 bucket | Temporary completed audio |
| OMMR | Authorized external Go HTTP service | Search and identity matching |

The API and worker must use the same compatible application image and configuration schema. They run different commands.

No provider API or OMMR credential is placed in the frontend. API and worker communicate using Redis and storage credentials.

## 2. Local development

Expected local topology:
- FastAPI API container/process;
- RQ worker process;
- Redis container;
- local filesystem artifact storage;
- mock OMMR HTTP server or fixture adapter.

The current local extraction workflow uses the shared filesystem volume and a mock OMMR fixture or authorized OMMR deployment. Do not run an extraction against content without the rights or permission to download it. The Compose stack supports this workflow from the repository root:

1. Copy `.env.example` to `.env`.
2. Run `docker compose up --build`.
3. Check `GET /healthz` and `GET /readyz` at `http://localhost:8000`.

Compose starts Redis, the API and an RQ worker. The worker now requires Node.js, yt-dlp, FFmpeg and FFprobe and processes only the accepted YouTube Music link carried in the server-created job payload. API and worker share the local artifacts volume. For local Python development, run `uv lock`, `uv sync --frozen`, then `uv run uvicorn app.main:app --reload`. Run `uv run ruff format --check .`, `uv run ruff check .` and `uv run pytest` before pushing.

The Docker image installs yt-dlp as a Python dependency, FFmpeg/FFprobe from the Debian package and the Node.js 24 runtime used by yt-dlp. API and worker must use the same image version.

## 3. Environment configuration

The implementation must validate settings at startup. Names below are the baseline names; no real values belong in Git.

### Application

| Variable | Required | Purpose |
|---|---|---|
| APP_ENV | Yes | development, test, staging or production |
| LOG_LEVEL | No | structured log level |
| API_HOST | No | bind address; default all interfaces inside container |
| API_PORT | No | API port |
| SYNCINIT_SERVICE_TOKEN | Yes outside local mock mode | server-to-server bearer credential |
| REQUEST_TIMEOUT_SECONDS | No | overall bounded API operation timeout |

### Dependencies

| Variable | Required | Purpose |
|---|---|---|
| REDIS_URL | Yes | Redis connection |
| OMMR_BASE_URL | Yes for live integration | Authorized OMMR HTTP service origin |
| OMMR_TIMEOUT_SECONDS | No | upstream timeout |
| OMMR_SEARCH_SOURCES | No | default apple music and ytmusic source list |

### Worker limits

| Variable | Required | Purpose |
|---|---|---|
| MAX_QUEUE_SIZE | No | maximum number of waiting audio jobs |
| MEDIA_PROCESS_TIMEOUT_SECONDS | No | timeout for each media subprocess |
| MEDIA_PROCESS_TERMINATION_GRACE_SECONDS | No | grace period before force-killing a subprocess group |
| MAX_AUDIO_DOWNLOAD_BYTES | No | maximum downloaded source bytes |
| MAX_AUDIO_OUTPUT_BYTES | No | maximum generated MP3 bytes |
| MAX_AUDIO_DURATION_SECONDS | No | maximum permitted output duration |
| YTDLP_SOCKET_TIMEOUT_SECONDS | No | network timeout for yt-dlp |
| SEARCH_RESULT_TTL_SECONDS | No | lifetime of search references |
| JOB_METADATA_TTL_SECONDS | No | lifetime of job metadata |
| ARTIFACT_TTL_SECONDS | Yes | artifact retention lifetime |
| YTDLP_PATH | No | yt-dlp executable path if not invoked as a Python module |
| NODE_BINARY | No | selected Node.js runtime path |
| FFMPEG_PATH | No | FFmpeg executable path |
| FFPROBE_PATH | No | FFprobe executable path |

### Object storage

| Variable | Required in R2 mode | Purpose |
|---|---|---|
| STORAGE_BACKEND | Yes | local or s3 |
| R2_ENDPOINT_URL | Yes | S3-compatible endpoint |
| R2_BUCKET | Yes | private bucket name |
| R2_ACCESS_KEY_ID | Yes | secret access key ID |
| R2_SECRET_ACCESS_KEY | Yes | secret access key |
| R2_REGION | No | S3-compatible region value |

The exact bucket lifecycle rules, token rotation and production network policy must be documented during deployment. Use a dedicated least-privilege R2 token.

## 4. Health and readiness

- /healthz: process liveness only; does not claim OMMR or worker success.
- /readyz: checks required local dependencies such as Redis and configured storage access with short timeouts.
- OMMR provider availability should be reported as a dependency status, not used to claim the whole process is dead.
- Worker health must be monitored separately from API health. A healthy API with no running workers is not a healthy extraction service.

Do not expose Redis URLs, OMMR host internals, bucket names, tokens or stack traces in public health responses.

## 5. Job and artifact lifecycle

1. Search references receive a short TTL.
2. Download job is created only after OMMR resolution succeeds.
3. Worker writes to a per-job temporary directory.
4. Completed artifact is uploaded to private storage.
5. Job state records artifact key, metadata and expiry.
6. API returns a short-lived file URL/redirect to an authenticated client.
7. Object lifecycle policy expires artifacts.
8. Phase 4 adds scheduled cleanup for orphaned local files, failed uploads and stale Redis metadata. Phase 3 removes each job's working directory on normal completion/failure/cancellation.

Redis and object storage can expire independently. Cleanup must tolerate already-missing keys and objects.

## 6. Logging and metrics

Structured logs should include:
- timestamp, severity, service and version;
- request ID and job ID;
- route/operation;
- OMMR request duration and status category;
- queue wait and job duration;
- worker attempt;
- extraction/conversion result;
- output size and format;
- sanitized error code.

Metrics to add:
- search request count and latency;
- OMMR failure/timeout rate;
- queued/running/completed/failed job counts;
- queue wait time;
- extraction and conversion duration;
- worker restarts and failures;
- temporary artifact bytes and expiry cleanup count;
- rejected requests and rate-limit events.

Never log bearer tokens, cookies, signed URLs, raw private URLs or unsanitized process output.

## 7. Deployment and release

- Build one immutable Docker image.
- Deploy the API and worker as separate services from the same image.
- Keep Redis private and require authentication/TLS where supported.
- Keep R2 private.
- Set exact service environment values in deployment settings.
- Run health/readiness checks after deployment.
- Run one controlled authorized staging extraction.
- Confirm the worker is consuming the correct Redis queue.
- Confirm artifact cleanup and signed URL expiry.
- Roll back to the previous image if the smoke test fails.

Do not assume a free hosting plan provides persistent disks, always-on workers, long request durations or enough memory for media conversion. Confirm provider limits before selecting a plan.

## 8. Backup and recovery

No SQL database exists in v1. Redis data is transient and can be discarded if references/jobs expire; active jobs may need to be failed or re-submitted after Redis loss. Audio artifacts are temporary and are not backed up as a permanent library.

After Redis recovery:
- ensure stale queued jobs are not silently marked completed;
- reconcile job state against object storage where possible;
- clean orphaned files and objects;
- expose failed/expired outcomes to Sync In It.

## 9. Incident handling

| Incident | First response |
|---|---|
| OMMR unavailable | Disable/mark search degraded; do not substitute another identity engine |
| Redis unavailable | Stop new search-reference/download creation; alert operations |
| Worker backlog | Check worker liveness, job duration and resource saturation |
| Extraction failures increase | Inspect sanitized yt-dlp version/exit categories and upstream availability |
| FFmpeg failures | Check image version, codecs, disk and output fixture |
| R2 upload failures | Do not mark job completed; retry boundedly |
| Expired file requested | Return explicit expired result; re-run only on user request |
| Sync In It import fails | Preserve room consistency; report import failure separately from extraction |

## 10. Cost control

- Bound worker concurrency.
- Bound maximum audio duration and output bytes.
- Apply request and job rate limits.
- Keep artifact TTL short enough for the Sync In It import window.
- Track storage bytes and queue age.
- Avoid always-on duplicate worker services until utilization requires them.
