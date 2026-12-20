# Delivery Roadmap

**Baseline:** Tune Fetcher v1  
**Status:** Phases 1–3 are merged to `main`. Phase 4 storage and cleanup implementation is on `feat/phase-4-r2-artifacts`; CI and live R2 acceptance are pending. Live authorized extraction against OMMR remains an external acceptance gate.

## Delivery principles

- Keep the frozen architecture and API contract as the baseline.
- Develop against mock OMMR responses while the OMMR access/licensing gate is open.
- Do not let one unresolved external dependency block unrelated scaffolding and test work.
- Every phase ends with demonstrable acceptance criteria.
- Do not integrate production Sync In It traffic until staging end-to-end tests pass.

## Phase 0 — Project and dependency readiness

**Goal:** establish lawful and reproducible access to external dependencies.

| ID | Work package | Deliverable | Exit criteria |
|---|---|---|---|
| DEP-01 | OMMR access decision | documented licensed/authorized OMMR deployment route | No assumed right to copy or run unlicensed OMMR source |
| DEP-02 | OMMR API contract | fixtures and adapter contract based on current docs | Search, resolve, no-match and accepted platform links represented |
| DEP-03 | Authorized-use policy | written source/content scope | Production use restricted to approved content |
| DEP-04 | Infrastructure choice | staging Redis, API/worker compute and storage plan | API and worker can run as separate services |
| DEP-05 | Integration credential | secret provisioning and rotation notes | Sync In It server can authenticate without exposing secrets to clients |

Mock adapter development may proceed before DEP-01 is complete.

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

## Phase 2 — OMMR search and recording resolution

**Goal:** make title search and identity resolution work.

**Current progress:** Phase 2 is merged to `main`. OMMR HTTP search/resolve, protected /api/search, Sync In It-compatible mapping, Redis-backed references, identity policy and strict accepted YouTube Music URL validation are implemented. CI passed.

| ID | Work package | Deliverable | Acceptance criteria |
|---|---|---|---|
| OMMR-01 | OMMR HTTP client | timeout-aware HTTPX adapter | Does not leak raw provider errors |
| OMMR-02 | Search service | GET /api/search | Returns normalized candidates in Sync In It-compatible shape |
| OMMR-03 | Search references | Redis-backed opaque IDs and TTL | ID cannot be used after expiry |
| OMMR-04 | Resolution service | OMMR /v1/resolve integration | Selected artist/title resolves using configured sources |
| OMMR-05 | YouTube link gate | accepted platform-link extraction | No extraction job without an accepted link |
| OMMR-06 | Contract suite | OMMR fixtures | No-match, partial provider, malformed and link-missing cases pass |

**Exit:** title search, result selection and identity resolution work against mock OMMR and an authorized staging instance when available. Mock-contract coverage is implemented; live OMMR verification remains blocked by the external access/licensing prerequisite in DISC-001 and DISC-002.

## Phase 3 — Queue and worker extraction pipeline

**Goal:** run long operations outside API processes.

**Current progress:** Download-job API, Redis state, idempotency, RQ enqueue/cancellation, yt-dlp/FFmpeg/FFprobe adapter, process timeouts and local artifact streaming are merged to `main`. Automated CI passed; a controlled authorized live extraction remains an external exit gate. The API requires `authorized_use: true` as an explicit request attestation.

| ID | Work package | Deliverable | Acceptance criteria |
|---|---|---|---|
| JOB-01 | RQ integration | enqueue and worker bootstrap | API never runs extraction inline |
| JOB-02 | Job state model | queued/running/completed/failed/cancelled | State transitions are covered by tests |
| JOB-03 | Idempotency | safe create retry behavior | Duplicate request does not create uncontrolled duplicate jobs |
| EXT-01 | yt-dlp adapter | constrained extraction invocation | Only validated OMMR link is accepted |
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
- Configure Redis, R2, OMMR access and secrets.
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
    OMMR search + resolution          |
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
