# Architecture Decision Register

This file is the authoritative record of frozen technical decisions for Tune Fetcher v1. Each decision may be changed only by recording a superseding ADR and updating the affected documents and tests.

## ADR-001 — Independent API service

**Status:** Frozen  
**Decision:** Tune Fetcher is deployed independently and consumed through HTTP by Sync In It.

**Reasoning:** Audio extraction has different runtime, CPU, memory and failure characteristics from room signaling. An API boundary permits reuse by browser, Android and iOS clients through Sync In It without coupling the extractor to the room process.

**Consequences:** No Tune Fetcher code is embedded in Sync In It. The room service owns room import after it retrieves the completed artifact.

## ADR-002 — Python 3.12 and FastAPI

**Status:** Frozen  
**Decision:** Python 3.12, FastAPI, Pydantic v2, HTTPX and uv are the API/application stack.

**Reasoning:** Python has a direct yt-dlp integration ecosystem; FastAPI provides typed HTTP contracts and asynchronous orchestration.

**Consequences:** API handlers must not run long media extraction inline. Dependencies are pinned in uv.lock.

## ADR-003 — OMMR is the only music identity engine

**Status:** Superseded by ADR-015  
**Decision:** OMMR handles candidate search and cross-provider recording identity. Tune Fetcher only adapts its outputs.

**Explicit exclusions:** Google Search, official-channel verification, audio fingerprinting and a separate ranking/matching engine are not part of v1.

**Consequences:** No accepted OMMR match or no accepted YouTube Music / YouTube link means no extraction job. Never invent or substitute a link.

## ADR-004 — yt-dlp and FFmpeg for extraction and conversion

**Status:** Frozen  
**Decision:** yt-dlp handles media extraction; FFmpeg and FFprobe handle conversion and output validation. Node.js LTS is included as the selected JavaScript runtime for yt-dlp support.

**Consequences:** Versions must be pinned and updated deliberately. The worker runs as a constrained subprocess/container. This decision does not authorize extraction of content the user has no right to download.

## ADR-005 — RQ and Redis for asynchronous jobs

**Status:** Frozen  
**Decision:** RQ is the background job system and Redis is its queue backend.

**Reasoning:** It meets the v1 need for queued extraction without adding another broker.

**Consequences:** API and worker run as separate processes. Redis stores short-lived search references and job state. Job lifecycle and idempotency must be explicit.

## ADR-006 — No SQL database in v1

**Status:** Frozen  
**Decision:** Do not introduce PostgreSQL or SQLite for v1.

**Reasoning:** Tune Fetcher has no persistent account, billing or music-library domain. Redis and temporary object storage cover the current lifecycle.

**Consequences:** Search references and job state expire. A future requirement for durable history must trigger a separate data-store ADR.

## ADR-007 — Temporary object storage

**Status:** Frozen  
**Decision:** Use a local filesystem adapter in development and private S3-compatible object storage in production, with Cloudflare R2 as the target.

**Consequences:** Generate short-lived signed file URLs or serve through an authenticated endpoint. Artifact expiry and cleanup are mandatory. No public bucket or permanent library.

## ADR-008 — Sync In It owns rooms and playback

**Status:** Frozen  
**Decision:** Sync In It owns room membership, host authorization, shared queue, room media storage and synchronized playback.

**Consequences:** Tune Fetcher returns a processed temporary artifact only. It must not implement room state, WebSocket room protocol, readiness gates or playback scheduling.

## ADR-009 — Asynchronous download API, not a blocking provider call

**Status:** Frozen  
**Decision:** The primary download contract is POST /v1/downloads followed by status polling and file retrieval.

**Reasoning:** Extraction can be slow and should not hold API request workers. The current Sync In It /api/track provider contract expects an immediate URL and is not sufficient for an asynchronous worker.

**Consequences:** Sync In It's server-side /music/add handler must orchestrate job creation, bounded polling and file import. Its browser-facing request can remain stable. Do not simply configure PROVIDER_URL and assume the old /api/track path works.

## ADR-010 — Authorized content only

**Status:** Frozen  
**Decision:** The service processes only audio the requesting user owns or is authorized to download.

**Explicit exclusions:** DRM removal, access-control circumvention, private-content extraction and arbitrary URL downloading are prohibited.

**Consequences:** A public URL or OMMR match is not proof of download permission. Production operation requires an approved content-use policy.

## ADR-011 — OMMR source licensing is an external gate

**Status:** Superseded by ADR-015  
**Decision:** Treat OMMR as an external HTTP service. Do not copy, vendor, fork or redistribute its source code until a code licence or explicit permission is established.

**Reasoning:** The current OMMR repository README states that it has no root code licence; its former MIT badge did not establish a licence grant.

**Consequences:** Develop using mock OMMR responses and a documented adapter contract while access and reuse rights are resolved. A live OMMR instance must be lawfully available before end-to-end production verification.


## ADR-012 — Use OMMR identity states without a second ranking engine

**Status:** Superseded by ADR-015  
**Decision:** Tune Fetcher consumes OMMR's `identity_status`; it does not calculate another score. `verified` and `strong` matches may proceed. `probable` requires explicit user/service confirmation before job enqueue. `weak` or missing identity status is rejected.

**Reasoning:** OMMR is the authoritative cross-provider recording identity engine. A small confirmation gate for its probable state is not a separate matching/ranking system.

**Consequences:** The Phase 3 download API must expose an explicit probable-match confirmation field. The worker must receive only the accepted OMMR `ytmusic` platform link, never an arbitrary URL or inferred link.


## ADR-013 — Require an explicit authorized-use attestation for extraction

**Status:** Accepted

**Context:** Tune Fetcher resolves a recording identity and receives an accepted YouTube Music link from OMMR. Neither a public video URL nor a successful identity match establishes that the requester has the rights or permission to download and convert the underlying audio.

**Decision:** The download-job request requires `authorized_use: true`. This is an explicit assertion by the trusted Sync In It server that the requesting user owns or is authorized to download the selected content. Tune Fetcher does not treat the attestation as independent rights verification and does not bypass DRM, access controls, subscription restrictions or platform restrictions.

**Consequences:**
- Sync In It must only send this assertion after applying its own product/policy checks.
- The API rejects requests that omit the field or set it to false.
- Production release still requires legal/product review of applicable provider terms and copyright requirements.


## ADR-014 — Use a storage adapter and private R2 artifacts

**Status:** Accepted

**Context:** Phase 3 stored completed MP3 files on a shared local volume. Production API and worker instances must not depend on a shared persistent filesystem, and completed audio must remain private and temporary.

**Decision:** Keep a storage protocol between the worker/API and provider-specific storage. Use a local filesystem implementation for development and tests, and boto3 against Cloudflare R2's S3-compatible endpoint for production. Use opaque job IDs under a configured object prefix. The authenticated file route streams local files or redirects to a presigned R2 GET URL whose lifetime cannot exceed the artifact's remaining TTL.

**Expiry model:** An application cleanup process deletes objects at the job's recorded expiry and removes old unreferenced objects after an additional grace period. A one-day R2 bucket lifecycle rule is a delayed safety net, not the primary TTL mechanism. Run a single cleaner process unless distributed locking is introduced.

**Consequences:**
- The production R2 bucket must remain private; public bucket access and public custom-domain delivery are not enabled.
- R2 credentials are server-side secrets and must be least-privilege.
- The API, worker and cleanup process use the same storage configuration.
- Storage upload failure must not mark a job completed.
- Live R2 configuration and staging acceptance remain required before production use.


## ADR-015 — Use an original in-process metadata resolver

**Status:** Accepted; supersedes ADR-003, ADR-011 and ADR-012.

**Context:** The OMMR repository has no effective root code licence in its current GitHub repository metadata or current README. Tune Fetcher cannot copy/vendor that source or depend on an unconfigured remote OMMR endpoint. The product still needs title-first search, Apple/YouTube Music metadata comparison and a validated YouTube Music video ID.

**Decision:** Implement the required subset independently inside Tune Fetcher. Use the MIT-licensed `ytmusicapi` client for public YouTube Music song search and HTTPX against Apple's iTunes Search API for catalogue corroboration. Store the YouTube Music provider ID and the matching evidence in the short-lived Redis candidate reference. Do not include OMMR source code.

**Identity policy:**
- `strong`: title and artist metadata closely agree across providers and durations differ by no more than five seconds. This is metadata corroboration, not acoustic proof of the exact master recording or edition.
- `probable`: metadata partially agrees, duration evidence is missing, or Apple corroboration is unavailable; explicit confirmation is required before enqueueing.
- Invalid/incomplete provider IDs or candidate metadata are rejected.

**Explicit exclusions:** Google Search, official-uploader verification, audio fingerprinting and automatic best-result selection remain out of scope.

**Consequences:**
- `OMMR_BASE_URL` is no longer required or read by Tune Fetcher.
- Provider calls are external network dependencies; YouTube Music search failure fails the search request, while Apple failure degrades candidates to `probable`.
- `/api/search` response shape and the asynchronous download API remain compatible with Sync In It.
- Provider terms, content rights and live provider acceptance remain operational checks; a metadata match is not proof of download permission.
