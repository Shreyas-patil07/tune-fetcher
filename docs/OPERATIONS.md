# Operations and Deployment

**Status:** Local API/worker/Redis/cleanup Compose topology and the Render free-tier demo profile are implemented. Production R2 credentials, bucket lifecycle configuration and live acceptance remain operator setup.

## 1. Deployment topology

Production deploys these independent services:

| Service | Runtime | Role |
|---|---|---|
| Tune Fetcher API | Docker container, Python 3.12 | HTTP API and built-in metadata orchestration |
| Tune Fetcher worker | Same image, separate process | RQ jobs, yt-dlp, FFmpeg and artifact upload |
| Artifact cleanup | Same image, one dedicated process | Expired and orphaned artifact cleanup |
| Redis | Managed Redis or protected private instance | RQ queue and transient state |
| Artifact storage | Private Cloudflare R2 bucket | Temporary completed audio |
| Metadata providers | YouTube Music and Apple iTunes Search | Song discovery and catalogue cross-checking |

The API, worker and cleanup process must use the same compatible application image and configuration schema. Run exactly one cleanup instance; do not scale it horizontally without a distributed lock.

No provider credential is placed in the frontend. API and worker communicate using Redis and storage credentials.

## 2. Render free-tier demo profile

The repository includes a root `render.yaml` for a single free Docker web service. It references the existing `tune-fetcher-redis` Key Value instance in the same Render workspace and Singapore region.

The container starts three supervised child processes:
- FastAPI API, bound to Render's `PORT`;
- one RQ worker consuming the `audio` queue;
- one artifact cleanup process.

The supervisor exits the whole service if any child process exits unexpectedly. On SIGTERM/SIGINT it sends termination signals to all children and waits briefly before force-killing any remaining process. Docker Compose retains its separate API/worker/cleanup commands for local development.

The free profile uses:
- Render Free Web Service;
- Render Free Key Value;
- `STORAGE_BACKEND=local` and `LOCAL_STORAGE_PATH=/app/var/artifacts`;
- no R2 credentials or persistent disk;
- one worker process with its default single-job concurrency.

This profile is intentionally best-effort. Render free web services sleep after 15 minutes without inbound traffic and provide 512 MB RAM. Free Key Value offers 25 MB RAM without persistence. Local filesystem artifacts are ephemeral. A Redis restart loses search references, queued jobs and job metadata; a service restart or redeploy can remove MP3 artifacts. Media conversion can exceed the web service memory limit, and long jobs can be interrupted by sleep/redeploy. Use short, authorized test media only.

The free plan is not suitable for dependable long-running extraction or production playback imports. Do not add an uptime ping to evade free-tier sleep; it is not a reliability solution.

### Blueprint prerequisites and service wiring

- Keep the existing `tune-fetcher-redis` Key Value instance in the same workspace and Singapore region.
- The Blueprint references its `connectionString` using `fromService`; the connection string is not copied into Git.
- Provide a strong `SYNCINIT_SERVICE_TOKEN` secret during initial Blueprint setup.
- Set the exact same secret as `TUNE_FETCHER_SERVICE_TOKEN` on the Sync In It Render room service.
- Set `TUNE_FETCHER_URL` on Sync In It to the Tune Fetcher API's HTTPS origin.
- Set `MUSIC_SEARCH_SOURCES=applemusic,ytmusic` and `MUSIC_SEARCH_COUNTRY=IN` for the built-in resolver.
- Keep `STORAGE_BACKEND=local`; do not add R2 credentials to this free profile.

The repository that contains this Blueprint is `https://github.com/Shreyas-patil07/tune-fetcher`. Render reads the file from the selected branch during Blueprint creation/sync.

## 3. Local development

Expected local topology:
- FastAPI API container/process;
- RQ worker process;
- one artifact cleanup process;
- Redis container;
- local filesystem artifact storage;
- mock YouTube Music and Apple provider fixtures.

The current local extraction workflow uses the shared filesystem volume and provider fixtures for tests. Live search uses the built-in YouTube Music and Apple adapters. Do not run an extraction against content without the rights or permission to download it. The Compose stack supports this workflow from the repository root:

1. Copy `.env.example` to `.env`.
2. Run `docker compose up --build`.
3. Check `GET /healthz` and `GET /readyz` at `http://localhost:8000`.

Compose starts Redis, the API, an RQ worker and one artifact cleanup process. The worker requires Node.js, yt-dlp, FFmpeg and FFprobe and uses the canonical `www.youtube.com/watch` URL derived from the already-validated YouTube Music video ID; the YouTube Music URL remains the metadata identity reference. API, worker and cleanup share the local artifacts volume in development. For local Python development, run `uv lock`, `uv sync --frozen`, then `uv run uvicorn app.main:app --reload`. Run `uv run ruff format --check .`, `uv run ruff check .` and `uv run pytest` before pushing.

The Docker image installs yt-dlp as a Python dependency, FFmpeg/FFprobe from the Debian package and the Node.js 24 runtime used by yt-dlp. API and worker must use the same image version.

## 4. Environment configuration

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
| MUSIC_SEARCH_SOURCES | No | `applemusic,ytmusic`; YouTube Music is required |
| MUSIC_SEARCH_COUNTRY | No | Two-letter Apple storefront; defaults to `IN` |
| MUSIC_SEARCH_TIMEOUT_SECONDS | No | Apple catalogue HTTP timeout |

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
| MEDIA_DEBUG_LOGS | No | enables yt-dlp verbose diagnostics; keep false normally and enable only for a controlled reproduction |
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
| STORAGE_BACKEND | Yes | `local` or `s3`; `s3` selects the Cloudflare R2 adapter |
| R2_ENDPOINT_URL | Yes | HTTPS S3 API endpoint: `https://<ACCOUNT_ID>.r2.cloudflarestorage.com` |
| R2_BUCKET | Yes | Dedicated private bucket name |
| R2_ACCESS_KEY_ID | Yes | R2 S3 API access key ID |
| R2_SECRET_ACCESS_KEY | Yes | R2 S3 API secret access key |
| R2_REGION | No | `auto` by default |
| R2_ARTIFACT_PREFIX | No | Object prefix; defaults to `artifacts/` |
| ARTIFACT_DOWNLOAD_URL_TTL_SECONDS | No | Maximum signed GET URL lifetime; defaults to 60 seconds and is capped at 900 seconds |
| ARTIFACT_CLEANUP_INTERVAL_SECONDS | No | Application cleanup interval; defaults to 300 seconds |
| ARTIFACT_CLEANUP_ORPHAN_GRACE_SECONDS | No | Extra grace before deleting unreferenced objects; defaults to 300 seconds |

The R2 endpoint must use HTTPS. Use a dedicated R2 S3 API token with object read, write, list and delete permissions for this bucket. The API checks object availability and creates presigned GET URLs; the worker uploads objects; the cleanup process lists and deletes expired objects. Never commit R2 credentials.

Create a dedicated private bucket, for example `tune-fetcher-audio`. Configure an R2 lifecycle rule for the `artifacts/` prefix to delete objects after one day as a safety net. Application cleanup applies the more precise configured TTL; Cloudflare's lifecycle deletion is asynchronous and is not a substitute for the application cleaner. The sample [R2 lifecycle configuration](../infra/r2-lifecycle.json) is intended for a dedicated bucket. Applying a lifecycle replace/set operation may replace the bucket's entire lifecycle configuration, so preserve any existing rules.

## 5. Health and readiness

- /healthz: process liveness only; does not claim provider or worker success.
- /readyz: checks required local dependencies such as Redis and configured storage access with short timeouts.
- Metadata provider availability should be reported as a dependency status, not used to claim the whole process is dead.
- Worker health must be monitored separately from API health. A healthy API with no running workers is not a healthy extraction service.

Do not expose Redis URLs, provider internals, bucket names, tokens or stack traces in public health responses.

## 6. Job and artifact lifecycle

1. Search references receive a short TTL.
2. Download job is created only after the selected candidate passes local identity and URL validation.
3. Worker writes the validated MP3 to a per-job temporary directory.
4. The storage adapter atomically promotes the file to local storage or uploads it to the private R2 bucket under `${R2_ARTIFACT_PREFIX}${job_id}.mp3`.
5. Job metadata records the internal object key plus format, content type, size, duration and expiry. The key is not exposed in the API response.
6. The authenticated file route streams local files or returns a 307 redirect to a short-lived presigned R2 GET URL.
7. The cleanup process scans job metadata and deletes objects when `expires_at` has passed. It also removes old unreferenced objects after the artifact TTL plus the configured orphan grace period.
8. The bucket's one-day lifecycle rule is a delayed safety net if the application cleanup process is unavailable.

Redis job metadata and object storage can expire independently. Cleanup tolerates missing Redis records and already-missing objects. Keep exactly one cleanup process active; monitor its logs and artifact inventory. Do not rely on object lifecycle alone for hour-scale artifact TTLs.

## 7. Logging and metrics

Structured logs should include:
- timestamp, severity, service and version;
- request ID and job ID;
- route/operation;
- YouTube Music and Apple provider request duration and status category;
- queue wait and job duration;
- worker attempt;
- extraction/conversion result;
- output size and format;
- sanitized error code.

Metrics to add:
- search request count and latency;
- Provider failure/timeout rate;
- queued/running/completed/failed job counts;
- queue wait time;
- extraction and conversion duration;
- worker restarts and failures;
- temporary artifact bytes and expiry cleanup count;
- rejected requests and rate-limit events.

Never log bearer tokens, cookies, signed URLs, raw private URLs or unsanitized process output.

### Media extraction debugging

Every media subprocess logs its job ID, stage, tool name and elapsed time. Failed yt-dlp/FFmpeg runs include a bounded tail of the merged process output, with URL query strings and credential-like values redacted. FFprobe failures include sanitized stderr. The download job's public error remains generic; diagnostic details are for server-side Render logs only.

For a controlled reproduction, temporarily set MEDIA_DEBUG_LOGS=true on the Tune Fetcher service and redeploy. This adds yt-dlp verbose output while retaining diagnostic redaction and size limits. Reproduce one authorized test case, filter Render application logs by the job ID, then set MEDIA_DEBUG_LOGS=false again. Do not leave verbose mode enabled without an operational reason.

## 8. Deployment and release

- Build one immutable Docker image.
- For the normal production profile, deploy API and worker as separate services from the same image.
- For the Render free demo profile, run API, worker and cleanup under the single-container supervisor instead.
- Deploy exactly one cleanup process. Its object-list/delete credentials must be available in R2 mode.
- Keep Redis private and require authentication/TLS where supported.
- Keep R2 private.
- Set exact service environment values in deployment settings.
- Run health/readiness checks after deployment.
- Run one controlled authorized staging extraction.
- Confirm the worker is consuming the correct Redis queue.
- Confirm the cleanup process is running, expired objects are deleted, and signed URL expiry is shorter than or equal to artifact expiry.
- Roll back to the previous image if the smoke test fails.

Do not assume a free hosting plan provides persistent disks, always-on workers, long request durations or enough memory for media conversion. Confirm provider limits before selecting a plan.

## 9. Backup and recovery

No SQL database exists in v1. Redis data is transient and can be discarded if references/jobs expire; active jobs may need to be failed or re-submitted after Redis loss. Audio artifacts are temporary and are not backed up as a permanent library.

After Redis recovery:
- ensure stale queued jobs are not silently marked completed;
- reconcile job state against object storage where possible;
- clean orphaned files and objects;
- expose failed/expired outcomes to Sync In It.

## 10. Incident handling

| Incident | First response |
|---|---|
| Required metadata provider unavailable | Mark search degraded; do not fabricate results or bypass identity checks |
| Redis unavailable | Stop new search-reference/download creation; alert operations |
| Worker backlog | Check worker liveness, job duration and resource saturation |
| Extraction failures increase | Inspect sanitized yt-dlp version/exit categories and upstream availability |
| FFmpeg failures | Check image version, codecs, disk and output fixture |
| R2 upload failures | Do not mark job completed; retry boundedly |
| Expired file requested | Return explicit expired result; re-run only on user request |
| Sync In It import fails | Preserve room consistency; report import failure separately from extraction |

## 11. Cost control

- Bound worker concurrency.
- Bound maximum audio duration and output bytes.
- Apply request and job rate limits.
- Keep artifact TTL short enough for the Sync In It import window.
- Track storage bytes and queue age.
- Avoid always-on duplicate worker services until utilization requires them.
