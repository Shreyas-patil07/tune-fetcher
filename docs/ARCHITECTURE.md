# System Architecture

**Baseline:** Independent API with a separately operated worker  
**Status:** Frozen v1 architecture  
**Implementation status:** Phases 1–3 are merged; Phase 4 storage and cleanup adapters are implemented on the review branch.

## 1. Architecture decision

Tune Fetcher is a standalone service. Sync In It consumes its HTTP API. Tune Fetcher does not run inside the Sync In It room/signaling process and does not own rooms, clients, playback state or synchronization.

The v1 runtime contains:
- FastAPI application;
- RQ worker process;
- Redis;
- built-in YouTube Music and Apple catalogue adapters;
- temporary artifact storage behind a storage interface;
- a dedicated periodic cleanup process that reconciles Redis job metadata with local/R2 objects.

The API and worker share application code and configuration but run as separate processes/containers. Start with one API instance and one worker process group. Scale worker concurrency independently when measured demand requires it.

## 2. System context

```mermaid
flowchart TD
    USER["Sync In It user"]
    UI["Sync In It web / Android / iOS UI"]
    ROOM["Sync In It room service"]
    API["Tune Fetcher API"]
    META["YouTube Music + Apple metadata providers"]
    REDIS[("Redis")]
    WORKER["Tune Fetcher RQ worker"]
    YTDLP["yt-dlp"]
    MEDIA["FFmpeg / FFprobe"]
    STORE[("Temporary artifact storage")]

    USER --> UI
    UI --> ROOM
    ROOM --> API
    API --> META
    API --> REDIS
    REDIS --> WORKER
    WORKER --> YTDLP
    YTDLP --> MEDIA
    MEDIA --> STORE
    API --> STORE
```

The room service is the only component that imports completed audio into a room. Tune Fetcher returns a temporary artifact; it does not send audio to room members.

## 3. Logical layers

### 3.1 HTTP/API layer
- Parse and validate requests with Pydantic.
- Authenticate service clients.
- Apply request limits and correlation IDs.
- Call application services.
- Map application outcomes to stable HTTP responses.
- Avoid provider matching, extraction logic and storage internals in route handlers.

### 3.2 Application services
- Orchestrate title search, candidate retrieval and resolution.
- Create and inspect download jobs.
- Enforce state transitions and idempotency.
- Coordinate Redis references, RQ jobs and storage.
- Return typed application results.

### 3.3 Metadata provider adapters
- Search public YouTube Music song results through the `ytmusicapi` client.
- Query Apple's iTunes Search API for catalogue corroboration.
- Normalize provider-owned titles, artists, albums, durations and artwork.
- Compare title, artist and duration fields using bounded deterministic thresholds.
- Preserve provider identifiers as strings and create the YouTube Music URL from its validated video ID.
- Distinguish a valid no-match from provider failure or partial provider failure.

### 3.4 Worker/extractor layer
- Load a validated job payload.
- Resolve its stored candidate reference.
- Confirm the accepted YouTube link and allowed host.
- Run yt-dlp as a subprocess or isolated invocation with explicit arguments.
- Convert and inspect output using FFmpeg/FFprobe.
- Upload the finished artifact to temporary storage.
- Update job state and clean local work files in a finally/cleanup path.

### 3.5 Storage layer
- Local filesystem adapter for development and tests.
- S3-compatible adapter for production; Cloudflare R2 is the selected target.
- Store objects privately.
- Generate short-lived signed download URLs.
- Delete expired objects through lifecycle rules and/or a cleanup worker.

### 3.6 Infrastructure layer
- Redis for RQ queueing, short-lived search references and job metadata.
- Docker for consistent API/worker runtime.
- Structured logs and health checks.
- No SQL database in v1.

## 4. Main request flows

### 4.1 Search and candidate selection

```mermaid
sequenceDiagram
    participant UI as Sync In It UI
    participant ROOM as Room service
    participant API as Tune Fetcher API
    participant META as Metadata providers
    participant REDIS as Redis

    UI->>ROOM: Search title
    ROOM->>API: GET /api/search?q=...
    API->>META: YouTube Music search + Apple catalogue cross-check
    META-->>API: Candidate records and identity status
    API->>REDIS: Store minimal candidate references with TTL
    API-->>ROOM: Normalized candidate list
    ROOM-->>UI: Render results
    UI->>ROOM: Select result reference
```

Search results must be bounded. Tune Fetcher stores an opaque result reference and the minimal provider candidate context needed for download validation. Do not treat a user-facing numeric reference as a provider ID.

### 4.2 Resolve and create download job

```mermaid
sequenceDiagram
    participant CLIENT as Sync In It room service
    participant API as Tune Fetcher API
    participant META as Metadata providers
    participant REDIS as Redis
    participant WORKER as RQ worker
    participant STORAGE as Artifact storage

    CLIENT->>API: POST /v1/downloads {result_id, format}
    API->>REDIS: Load candidate reference
    API->>API: Validate stored candidate identity status and YouTube Music URL
    API->>REDIS: Enqueue job
    API-->>CLIENT: 202 {job_id, status=queued}
    REDIS-->>WORKER: Job available
    WORKER->>WORKER: Validate accepted YouTube URL
    WORKER->>WORKER: yt-dlp and FFmpeg
    WORKER->>STORAGE: Store validated artifact
    WORKER->>REDIS: Mark job completed
    CLIENT->>API: GET /v1/downloads/{job_id}
    API-->>CLIENT: completed + short-lived download URL
    CLIENT->>API: GET /v1/downloads/{job_id}/file
    API-->>CLIENT: Audio bytes or redirect to signed object URL
```

Resolution should occur before enqueueing, so invalid/no-match results do not occupy the extraction queue. Store the accepted resolution snapshot in the job payload; the worker must not reinterpret user input or search for a different song.

### 4.3 Sync In It import

The room service waits for the job to complete, retrieves the file, enforces its own room/track size limits and stores it using the existing room media upload path. It then broadcasts the normal track-added event. The established playback readiness and scheduling protocol remains unchanged.

## 5. Component ownership

| Component | Owns | Must not own |
|---|---|---|
| Tune Fetcher API | Search orchestration, resolution, job API, auth | Rooms, user sessions, speaker playback |
| Music metadata providers | Source catalogue records | Audio extraction or audio hosting |
| RQ worker | Long-running extraction and conversion | HTTP request serving or room state |
| Redis | Queue state and TTL-based transient data | Permanent business records |
| Artifact storage | Temporary processed audio | Permanent music library |
| Sync In It | UI, room authorization, shared queue and synchronized playback | Metadata matching implementation or yt-dlp runtime |

## 6. Data model (transient)

### SearchResultReference
- result_id: opaque Tune Fetcher identifier.
- title, artists, album, duration_ms, artwork_url: optional display fields.
- source_ids: provider IDs, retained as strings.
- resolution_input: selected artist/title and optional album.
- created_at, expires_at.

### DownloadJob
- job_id: opaque job identifier.
- result_id: source candidate reference.
- status: queued, running, completed, failed or cancelled.
- format: mp3 in v1.
- created_at, started_at, completed_at, expires_at.
- artifact_key, size_bytes, content_type, duration_seconds.
- error_code: sanitized stable code when failed.

Redis is not a permanent audit database. Job and reference data expire. The artifact store is not a user library.

## 7. Dependency rules

- API routes call application services only.
- Application services depend on adapter interfaces, not direct provider-specific HTTP calls.
- Metadata provider adapters return normalized domain objects and do not call yt-dlp.
- Worker code receives a validated job contract and does not accept arbitrary source URLs.
- Storage implementation is hidden behind a storage interface.
- Sync In It never accesses Tune Fetcher's Redis or object-store credentials.
- Tune Fetcher never accesses Sync In It's room map or internal audio-object store.

## 8. Failure isolation

- Provider outages must not crash the API process.
- Redis outage makes search-reference/job creation unavailable and must be reported as not ready.
- Worker failure must update the job to a terminal failed state after bounded retries.
- Artifact upload failure must not mark a job completed.
- Expired artifacts return a stable not-found/expired response.
- Sync In It import failure must leave room state unchanged.
- No provider failure may trigger a fallback to an unaccepted song or arbitrary YouTube search.

## 9. Scaling path

1. Run one API container, one worker container and Redis.
2. Measure queue wait, extraction duration, worker CPU/memory and storage usage.
3. Increase worker concurrency within configured CPU, memory and provider limits.
4. Add worker pools by job class only if isolation is needed.
5. Add persistent metadata storage only if a real requirement emerges.
6. Extract further services only when independent ownership or measured scaling warrants it.

## 10. Explicit non-goals

Kubernetes, PostgreSQL, a microservice per provider, event sourcing, Google Search, uploader verification, audio fingerprinting, a complex learned ranking system, a Tune Fetcher frontend and permanent audio hosting are not part of v1.


## 11. Experimental audio discovery provider

The YouTube Music/Apple metadata resolver remains unchanged and does not produce an audio download URL. An isolated Openverse provider now exposes `GET /api/audio/search?q=...`, returning direct MP3 URLs for selected Wikimedia Commons results together with source, creator and licence metadata. Openverse audio durations are normalized as milliseconds.

The experimental adapter filters for:
- provider `wikimedia` and response source `wikimedia` (queried using the `wikimedia_audio` source filter);
- direct HTTPS MP3 media hosted by `upload.wikimedia.org`;
- Commons landing pages;
- Openverse catalogue labels CC0 or Public Domain Mark.

It does not proxy or re-host audio, and it does not replace the existing `POST /v1/downloads` worker. Openverse does not independently verify third-party licensing data; the API response makes this explicit. This is a narrow proof of concept and will not cover most commercial catalogue tracks. See `docs/AUDIO_PROVIDERS.md`.
