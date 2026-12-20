# Tune Fetcher

A standalone, API-first music discovery and authorized audio retrieval service for Sync In It.

**Product tagline:** Search. Match. Extract.  
**Architecture baseline:** Frozen v1

## Product direction

Tune Fetcher accepts a song title, searches supported music metadata providers through OMMR, resolves the selected recording identity, obtains the accepted YouTube Music / YouTube link, and processes an authorized audio extraction request. It returns a temporary audio artifact that Sync In It can import into its shared queue.

The user should only need to enter a song name. They should not have to find or paste a YouTube URL.

Tune Fetcher verifies **song identity**, not uploader authenticity. It does not attempt to establish whether a YouTube uploader is an official artist or label account.

## Frozen v1 architecture

- **Service type:** Independent API consumed by Sync In It.
- **API:** Python 3.12, FastAPI, Pydantic v2 and HTTPX.
- **Metadata and identity:** OMMR, treated as an external HTTP service.
- **Audio processing:** yt-dlp, FFmpeg and FFprobe.
- **JavaScript runtime for yt-dlp:** Node.js LTS, pinned in the container image.
- **Background processing:** RQ workers backed by Redis.
- **Temporary artifacts:** Local filesystem in development and the free Render demo; private Cloudflare R2 is the production target.
- **Packaging:** Docker and Docker Compose.
- **Quality:** Pytest, Ruff and GitHub Actions.
- **Database:** No SQL database in v1. Redis holds short-lived search references and job state; object storage holds expiring audio artifacts.

## Current implementation

The current implementation contains:
- FastAPI application factory, validated settings, request IDs and bearer-token authentication.
- OMMR HTTP client for /v1/search and /v1/resolve.
- Protected GET /api/search with Sync In It-compatible results and Redis-backed search references.
- OMMR identity-state policy and strict YouTube Music link validation.
- Protected POST /v1/downloads with probable-match confirmation and an explicit authorized-use attestation.
- Redis-backed job state, Idempotency-Key handling, RQ enqueue/cancel operations and job polling.
- An RQ worker that revalidates the OMMR YouTube Music link, runs yt-dlp, converts to MP3 with FFmpeg and inspects output with FFprobe.
- Bounded queue depth, input/output size, media duration and process runtime.
- A storage interface with atomic local-file storage and a boto3-backed private R2 adapter.
- Authenticated local streaming or a short-lived signed R2 redirect from the same file route.
- A dedicated cleanup process for expired artifacts and old unreferenced objects.
- A Render free-tier process supervisor that runs API, worker and cleanup together in one Docker web service.
- Mock-backed tests for API contracts, storage adapters, signed redirects, expiry cleanup, idempotency, state changes, URL validation and media inspection.

## Render free-tier deployment

The root `render.yaml` defines a free Docker web service in Singapore. It references the existing `tune-fetcher-redis` Render Key Value instance through a Blueprint service reference. API, RQ worker and cleanup run as supervised child processes in the same container.

This is a **demo / low-traffic configuration**, not a reliable production deployment:

- Render free web services can sleep after 15 minutes without inbound traffic.
- Free instances have 512 MB RAM. yt-dlp and FFmpeg can exceed this on larger media.
- Free Key Value has 25 MB RAM and no persistence. A Redis restart loses queued jobs, search references and job state.
- Local artifact storage is ephemeral. A service restart or redeploy can remove completed audio.
- Worker execution pauses when the web service sleeps; do not rely on long-running jobs.
- OMMR must be supplied as an authorized, reachable `OMMR_BASE_URL`. No hosted OMMR URL is assumed or bundled.
- The OMMR repository currently has no root code licence. Do not copy or self-host its source until the licence or written permission is established.

To create the Render Blueprint, connect this repository to Render and create a Blueprint from the root `render.yaml`. The existing Redis instance must remain in the same Render workspace and Singapore region. Supply `SYNCINIT_SERVICE_TOKEN` as a secret during initial Blueprint setup. Set the same value as `TUNE_FETCHER_SERVICE_TOKEN` on the Sync In It room service, and set `TUNE_FETCHER_URL` to the deployed API origin.

Do not put either service token in frontend/Vite environment variables. Do not configure R2 for this free profile.

## Local development

Requirements: Python 3.12, uv and Docker Compose.

1. Create the local environment file:

   ```powershell
   Copy-Item .env.example .env
   ```

2. Start API, worker, cleanup process and Redis:

   ```bash
   docker compose up --build
   ```

3. Verify the API:

   ```bash
   curl http://localhost:8000/healthz
   curl http://localhost:8000/readyz
   ```

For local Python development:

```bash
uv lock
uv sync --frozen
uv run uvicorn app.main:app --reload
uv run ruff format --check .
uv run ruff check .
uv run pytest
```

The first `uv lock` generates the dependency lockfile. Commit `uv.lock` after dependency resolution; do not silently update it during unrelated work. The default local profile uses filesystem storage. For R2, configure the optional `R2_*` values in `.env`, change `STORAGE_BACKEND` to `s3`, and create the private bucket and lifecycle rule using [the operations guide](docs/OPERATIONS.md) and [the lifecycle reference](infra/r2-lifecycle.json).

## System boundary

Tune Fetcher owns search orchestration, OMMR resolution, download job orchestration, audio extraction, conversion, temporary artifact storage and its public API.

Sync In It owns its user interface, room membership, host permissions, shared queue, audio distribution to speakers and synchronized playback. Tune Fetcher must not be embedded in or coupled to Sync In It's room/signaling process.

## Documentation map

| Document | Purpose |
|---|---|
| [Project requirements](docs/PRD.md) | Scope, users, functional requirements and acceptance |
| [System architecture](docs/ARCHITECTURE.md) | Components, boundaries, workflows and deployment topology |
| [Technical stack](docs/TECH_STACK.md) | Frozen technologies, runtime and dependency responsibilities |
| [API contract](docs/API_CONTRACT.md) | Search, download jobs, responses, errors and compatibility routes |
| [Sync In It integration](docs/INTEGRATION.md) | Exact responsibility split and integration contract |
| [Security](docs/SECURITY.md) | Authentication, URL validation, abuse controls and content boundaries |
| [Testing](docs/TESTING.md) | Test layers, fixtures and release gates |
| [Roadmap](docs/ROADMAP.md) | Ordered delivery phases and exit criteria |
| [Decision register](docs/DECISIONS.md) | Frozen ADRs and their consequences |
| [Discovery register](docs/DISCOVERY.md) | Open external prerequisites and owner decisions |
| [Operations](docs/OPERATIONS.md) | Configuration, deployment, storage lifecycle and observability |
| [Contributor roadmap](docs/CONTRIBUTOR_ROADMAP.md) | Workstream division, dependencies and definition of done |

## Working rules

1. The documents in this repository are the engineering source of truth for Tune Fetcher v1.
2. Do not change a frozen decision silently. Record a superseding ADR and update affected contracts.
3. Do not copy, vendor, fork or redistribute OMMR source code until its code licence or explicit permission is established. Its current repository README reports no root code licence.
4. Until OMMR access and reuse rights are settled, develop against a mock OMMR adapter and contract fixtures.
5. Do not introduce PostgreSQL, Kubernetes, microservices or another queue system without a documented requirement and ADR.
6. Keep API routes thin. Business orchestration belongs in services; extraction belongs in workers.
7. Never accept arbitrary user-supplied URLs for extraction. The extractor receives only an accepted YouTube identity link produced by the OMMR resolution flow.
8. Only process content the requesting user owns or is authorized to download. Do not bypass DRM, access controls or platform restrictions.
9. Never store provider credentials, API keys, private cookies, signed URLs or personal data in Git.
10. Update API docs, tests, roadmap and decision records when a public contract changes.

## External project references

- [Sync In It](https://github.com/Shreyas-patil07/Sync-in-it)
- [Sync In It Lite architecture](https://github.com/Shreyas-patil07/Sync-in-it/blob/main/docs/Lite.md)
- [OMMR](https://github.com/Wilooper/OpenMusicMetadataResolver-OMMR)
- [yt-dlp](https://github.com/yt-dlp/yt-dlp)
- [FFmpeg](https://ffmpeg.org/)
- [TechnoServe ERP documentation reference](https://github.com/sanchit2957/-technoserve-erp)

## Readiness note

A successful free-tier deployment proves the API and worker process start. It does not prove live OMMR search, durable queued jobs, persistent audio artifacts or production readiness. OMMR licensing/hosting, service credentials and the authorized-use policy must be resolved before external production traffic is enabled.
