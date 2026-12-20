# Delivery Roadmap

**Baseline:** Tune Fetcher v1  
**Status:** Phases 1–4 provide the API, worker and storage baseline. The built-in metadata resolver is being implemented on `feat/builtin-metadata-resolver`; its provider acceptance and CI gates are pending.

## Delivery principles

- Keep the frozen architecture and API contract as the baseline.
- Develop against mock provider responses and keep live provider acceptance separate from unit tests.
- Do not let one unresolved external dependency block unrelated scaffolding and test work.
- Every phase ends with demonstrable acceptance criteria.
- Do not integrate production Sync In It traffic until staging end-to-end tests pass.

## Phase 0 — Provider and usage readiness

**Goal:** establish lawful and reproducible access to external dependencies.

| ID | Work package | Deliverable | Exit criteria |
|---|---|---|---|
| DEP-01 | Metadata provider access | documented YouTube Music/Apple provider contract and usage review | No assumed right to bypass provider restrictions |
| DEP-02 | Resolver contract | fixtures for provider records and local identity states | Search, probable, strong, no-match and malformed records represented |
| DEP-03 | Authorized-use policy | written source/content scope | Production use restricted to approved content |
| DEP-04 | Infrastructure choice | staging Redis, API/worker compute and storage plan | API and worker can run as separate services |
| DEP-05 | Integration credential | secret provisioning and rotation notes | Sync In It server can authenticate without exposing secrets to clients |

Provider adapter development may proceed using fixtures; live requests require network/provider acceptance.

## Phase 1 — Backend foundation

**Goal:** create a safe and testable API skeleton.

**Current progress:** Phase 1 is merged to `main`. The FastAPI app factory, settings, bearer-token dependency, error envelope, request IDs, health/readiness endpoints, RQ worker bootstrap, Docker/Compose and CI workflow are in place. CI passed on the Phase 1/2 merge sequence.

| ID | Work package | Deliverable | Acceptance criteria |
|---|---|---|---|
| FND-01 | Python project | Python 3.12, FastAPI, Pydantic v2, uv.lock | Reproducible local installation |
| FND-02 | Configuration | validated environment-based settings | Missing required production settings fail clearly |
| FND-03 | API base | application factory, request ID, error envelope | OpenAPI schema and error contract are stable |
| FND-04 | Authentication | server-to-server bearer token dependency | Protected routes reject missing/invalid tokens |
| FND-05 | Health | /healthz and /readyz | Liveness and dependency readiness are distinct |
| FND-06 | Docker | API and worker entrypoints in one image | API and worker can run independently |
| FND-07 | CI | Ruff, pytest, dependency and image checks | CI blocks regressions |

**Exit:** API starts locally, health routes work, protected route tests pass, Docker image builds and the CI workflow passes. The scaffold exists; this exit gate remains open until CI evidence is available.

## Phase 2 — Built-in metadata search and recording matching

**Goal:** make title search and identity resolution work.

**Current progress:** The original remote OMMR adapter is being replaced by an in-process resolver on `feat/builtin-metadata-resolver`. It searches YouTube Music and cross-checks Apple's catalogue, then stores provider IDs and identity status in Redis references. CI and live provider acceptance are pending.

| ID | Work package | Deliverable | Acceptance criteria |
|---|---|---|---|
| META-01 | YouTube Music adapter | ytmusicapi public song search | Bounded song results and valid video IDs |
| META-02 | Apple catalogue adapter | HTTPX iTunes Search client | Provider failure degrades candidates to probable |
| META-03 | Identity matcher | title/artist/duration comparison | Strong/probable states are deterministic and tested |
| META-04 | Search API | GET /api/search | Returns normalized candidates in Sync In It-compatible shape |
| META-05 | Redis result references | Opaque numeric IDs and TTL | Candidate cannot be used after expiry |
| META-06 | URL/identity gate | Validate stored YouTube Music URL and ID | No extraction job without a valid candidate |

**Exit:** title search, result selection and local identity matching pass provider-fixture tests, then succeed against live provider APIs from the deployed environment.

## Phase 3 — Queue and worker extraction pipeline

**Goal:** run long operations outside API processes.

**Current progress:** Download-job API, Redis state, idempotency, RQ enqueue/cancellation, yt-dlp/FFmpeg/FFprobe adapter, process timeouts and local artifact streaming are merged to `main`. Automated CI passed; a controlled authorized live extraction remains an external exit gate. The API requires `authorized_use: true` as an explicit request attestation.

| ID | Work package | Deliverable | Acceptance criteria |
|---|---|---|---|
| JOB-01 | RQ integration | enqueue and worker bootstrap | API never runs extraction inline |
| JOB-02 | Job state model | queued/running/completed/failed/cancelled | State transitions are covered by tests |
| JOB-03 | Idempotency | safe create retry behavior | Duplicate request does not create uncontrolled duplicate jobs |
| EXT-01 | yt-dlp adapter | constrained extraction invocation | Only a validated YouTube Music URL from the stored candidate is accepted |
| EXT-02 | FFmpeg conversion | MP3 output | Valid output is generated for authorized test input |
| EXT-03 | FFprobe inspection | output metadata check | Invalid, empty or wrong-format output is rejected |
| EXT-04 | Process lifecycle | timeout, cancellation and cleanup | Child processes and temp files are cleaned |
| JOB-04 | Status API | job polling contract | Sync In It can observe terminal states |

**Exit:** a controlled authorized test job completes and produces a validated MP3. Mock tests are in place; a live authorized extraction has not yet been verified.

## Phase 4 — Temporary artifact storage

**Goal:** make results retrievable without permanent hosting.

**Current progress:** The filesystem and boto3 S3-compatible adapters, authenticated R2 redirect, short-lived URL policy, cleanup process and one-day R2 lifecycle reference are implemented on `feat/phase-4-r2-artifacts`. CI and a live R2 acceptance test are pending; no production bucket or credentials have been configured.

| ID | Work package | Deliverable | Acceptance criteria |
|---|---|---|---|
| STO-01 | Storage interface | filesystem and S3-compatible adapters | API/worker do not depend on a concrete storage class |
| STO-02 | R2 integration | private bucket upload | Uploaded artifact is not publicly browsable |
| STO-03 | File route | authenticated download or signed redirect | Only job owner/client can retrieve an unexpired artifact |
| STO-04 | Expiry | object lifecycle + app cleanup | Artifact is removed after TTL |
| STO-05 | Metadata | size, content type, duration, expiry | Download response is internally consistent |

**Exit:** API returns a retrievable temporary MP3 and expired files are inaccessible.

## Phase 5 — Sync In It integration

**Goal:** complete the user-facing workflow without changing synchronized playback.

| ID | Work package | Deliverable | Acceptance criteria |
|---|---|---|---|
| SYNC-01 | Search adapter | room service calls Tune Fetcher /api/search | Existing Lite search UI renders results |
| SYNC-02 | Async import | room-service /music/add submits and polls a job | No blocking /api/track assumption remains |
| SYNC-03 | File transfer | room service retrieves artifact | Room size and content-type limits are enforced |
| SYNC-04 | Queue import | use existing createTrack path | Track appears in the normal shared queue |
| SYNC-05 | Regression | full Lite room test | Multi-device readiness and playback remain unchanged |
| SYNC-06 | Error UX | job failure/timeout messaging | No partial queue entry is created |

**Exit:** user can search a title, select a result, import authorized audio and play it in a synchronized room.

## Phase 6 — Production hardening and release

**Goal:** verify the service under production-like constraints.

- Deploy separate API and worker services.
- Configure Redis, R2, provider search settings and service secrets.
- Set resource, duration, size, rate and queue limits.
- Verify authentication, SSRF protections and process isolation.
- Enable structured logs and basic operational metrics.
- Run staging end-to-end tests.
- Document rollback and credential rotation.
- Publish v1 only after all external usage prerequisites are approved.

## Dependency overview

    External/legal prerequisites ----+
                                     |
    Foundation ----------------------+
             |                       |
             v                       |
    Built-in provider search + matching          |
             |                       |
             v                       |
    Queue + worker + extraction       |
             |                       |
             v                       |
    Temporary storage ---------------+
             |
             v
    Sync In It async import
             |
             v
    End-to-end regression and release

## Release definition

V1 is complete only when the user-facing title-to-audio workflow works through Sync In It, the async API/worker pipeline is tested, artifacts expire, the room playback protocol remains intact, and the open external prerequisites are closed.
