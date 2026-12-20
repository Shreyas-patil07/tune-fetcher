# Contributor Roadmap

**Project:** Tune Fetcher  
**Audience:** Backend contributors, integration contributors and project coordinator  
**Baseline:** Frozen v1 architecture; Phases 1–3 merged to `main`; Phase 4 storage/cleanup implementation on `feat/phase-4-r2-artifacts`.

This roadmap divides the implementation into workstreams with clear ownership, dependencies, interfaces and acceptance criteria. It is a working plan for parallel development, not permission to change the architecture independently.

## 1. Read before coding

Read in this order:

1. [Root README](../README.md) — project status and source-of-truth rules.
2. [PRD](PRD.md) — product requirements and non-goals.
3. [Architecture](ARCHITECTURE.md) — component boundaries and data flows.
4. [Technical Stack](TECH_STACK.md) — frozen technologies.
5. [API Contract](API_CONTRACT.md) — public route and payload contract.
6. [Sync In It Integration](INTEGRATION.md) — upstream/downstream responsibility split.
7. [Security](SECURITY.md) — authentication and extractor boundaries.
8. [Testing](TESTING.md) and [Operations](OPERATIONS.md) — quality and runtime expectations.
9. [Roadmap](ROADMAP.md), [Decision Register](DECISIONS.md) and [Discovery Register](DISCOVERY.md) — dependencies and open gates.

If implementation conflicts with a frozen decision or API contract, stop and resolve it before merging.

## 2. Current baseline — do not assume implementation exists

Current implementation baseline:
- FastAPI application factory, environment settings and request-ID middleware are implemented.
- Bearer-token authentication dependency and standardized HTTP/validation error handlers are implemented.
- Liveness and Redis readiness routes are implemented.
- An RQ worker entrypoint is implemented; no extraction jobs are registered yet.
- Dockerfile, Compose services, .env.example, .python-version and GitHub Actions CI are present.
- Health, authentication, settings and error-envelope tests are present.
- Built-in metadata search and local matching are being implemented on `feat/builtin-metadata-resolver`; Redis-backed search references are already implemented.
- Phase 3 download jobs, idempotency, polling/cancellation, yt-dlp/FFmpeg/FFprobe worker and local artifact streaming are implemented; automated CI is pending.
- R2 storage, production cleanup, Sync In It integration and staging acceptance are not implemented.

Check the current branch and CI before taking a task. Do not assume live provider search or authorized media extraction has passed staging acceptance.

## 3. Suggested workstream split

| Workstream | Ownership | Main outputs | Depends on |
|---|---|---|---|
| A. API foundation and security | FastAPI scaffold, settings, auth, health, error handling, CI | Secure API shell and shared schemas | Frozen stack |
| B. Metadata providers and search | ytmusicapi client, Apple catalogue adapter, identity matcher, result mapping, Redis references | Title search and validated YouTube Music candidate | Mock provider fixtures; live provider access gate |
| C. Job queue and extraction | RQ, Redis jobs, yt-dlp, FFmpeg, process isolation | Validated MP3 extraction jobs | A and B contracts |
| D. Storage and operations | Local/R2 storage, signed files, TTL cleanup, deployment | Temporary artifact lifecycle | C job output contract |
| E. Sync In It integration | Room-service client, job polling, file import, regression tests | End-to-end title-to-room flow | Stable API and staging service |
| F. Integration/release coordination | Contract review, cross-service CI, docs, staging acceptance | Release evidence and coordinated versioning | All workstreams |

For a small team, combine workstreams instead of creating more services. Keep one accountable owner per workstream. Each contributor owns tests and documentation for their changes.

## 4. Dependency and parallel work

- A establishes application scaffolding and shared schemas first.
- B can build provider adapters and matching against fixtures while A builds the API shell.
- C can implement the extractor wrapper and local-media tests while B implements resolution, but it must not invent a substitute identity result.
- D can define the storage interface and local adapter while C defines the artifact metadata contract.
- E can create a mock Tune Fetcher client and update Sync In It orchestration after API schemas stabilize.
- F owns cross-repository contract coordination and end-to-end release gates.

Do not let two contributors edit the same API contract, Redis key namespace or storage lifecycle independently.

## 5. Work packages

### Workstream A — API foundation and security

| ID | Deliverable | Acceptance |
|---|---|---|
| API-01 | Python 3.12 + uv project scaffold | Lockfile installs reproducibly |
| API-02 | FastAPI app factory and route registration | OpenAPI document builds |
| API-03 | Pydantic request/response schemas | Invalid payloads return stable errors |
| API-04 | Environment configuration | Production fails fast on missing required settings |
| API-05 | Bearer authentication | Protected route tests reject invalid credentials |
| API-06 | Request IDs and structured logging | Correlation ID is present and secrets are redacted |
| API-07 | Health/readiness | API liveness and dependency readiness differ |
| API-08 | Docker API/worker entrypoints | Both processes start from the same image |
| API-09 | CI pipeline | Ruff, pytest, scanning and image build pass |

### Workstream B — Metadata providers and search

| ID | Deliverable | Acceptance |
|---|---|---|
| META-01 | YouTube Music adapter | Public song search through ytmusicapi |
| META-02 | Apple catalogue adapter | iTunes Search request/response validation |
| META-03 | Identity matcher | Strong/probable thresholds tested with provider fixtures |
| META-04 | Search response adapter | Provider candidates map to Sync In It's documented response |
| META-05 | Redis result reference store | Opaque numeric reference expires and cannot be reused |
| META-06 | Accepted YouTube link gate | No invalid ID or URL can create a job |

Live provider acceptance depends on network access, provider availability and applicable provider terms.

### Workstream C — Queue and extraction

| ID | Deliverable | Acceptance |
|---|---|---|
| JOB-01 | RQ queue configuration | API enqueues without doing extraction |
| JOB-02 | Job state and polling | All terminal states are represented |
| JOB-03 | Idempotency | Duplicate request key does not duplicate work |
| EXT-01 | yt-dlp adapter | URL and options are server-controlled |
| EXT-02 | FFmpeg conversion | Authorized test input produces valid MP3 |
| EXT-03 | FFprobe inspection | Invalid/empty output is rejected |
| EXT-04 | Timeout/cancellation | Child processes terminate and temp files clean |
| EXT-05 | Resource limits | Duration, size, CPU/memory and concurrency are bounded |

### Workstream D — Storage and operations

| ID | Deliverable | Acceptance |
|---|---|---|
| STO-01 | Storage interface | Worker/API depend on contract, not storage provider |
| STO-02 | Local adapter | Tests can read/write/delete temporary artifacts |
| STO-03 | R2 adapter | Private upload and signed URL work |
| STO-04 | File API | Authenticated user retrieves only its job artifact |
| STO-05 | TTL cleanup | Expired and orphaned artifacts are deleted |
| OPS-01 | Docker Compose | API, worker and Redis run locally |
| OPS-02 | Deployment runbook | Separate API/worker settings documented |
| OPS-03 | Metrics and alerts | Queue backlog and worker failures are observable |

### Workstream E — Sync In It integration

| ID | Deliverable | Acceptance |
|---|---|---|
| SYNC-01 | Search call | Current Lite UI renders normalized Tune Fetcher candidates |
| SYNC-02 | Async job creation | Room service starts download with server token |
| SYNC-03 | Polling and timeout | Bounded poll handles queued/running/terminal status |
| SYNC-04 | Artifact retrieval | File size/type verified before room import |
| SYNC-05 | Queue insertion | Existing room track-added workflow works |
| SYNC-06 | Regression | Speaker readiness and scheduled playback remain unchanged |
| SYNC-07 | Failure handling | Failed extraction never adds an incomplete room track |

## 6. Pull request rules

Each PR must:
- reference task IDs;
- keep scope to one workstream where practical;
- include unit/contract tests;
- update the relevant docs and API schema;
- state whether a frozen decision is affected;
- avoid unrelated dependency upgrades;
- contain no credentials or real audio artifacts;
- pass CI before merge.

Cross-repository changes must be coordinated. Do not merge a Sync In It integration that expects API fields not present in the Tune Fetcher contract.

## 7. Definition of done

A work package is complete only when:
- implementation matches its documented boundary;
- success and failure cases are tested;
- resource and security constraints are enforced;
- logs are sanitized;
- docs and API contract are updated;
- CI passes;
- downstream dependencies are informed of any contract change.

A code merge is not the same as an end-to-end release. The final title-to-audio-to-room workflow must pass staging acceptance.
