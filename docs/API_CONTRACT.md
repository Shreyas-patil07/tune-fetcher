# API Contract

**API baseline:** v1  
**Status:** Search, download jobs, status, cancellation and the storage-backed file route are implemented. Phase 4 adds local/R2 adapters, authenticated signed R2 redirects and expiry cleanup.

## 1. Base conventions

- Production base URL is supplied by deployment configuration.
- All external traffic uses HTTPS.
- JSON request and response bodies use UTF-8.
- The main API is rooted at /v1.
- The search compatibility endpoint is /api/search to match the current Sync In It search adapter.
- All IDs are opaque Tune Fetcher references unless explicitly labelled as provider IDs.
- Provider IDs are strings; do not parse them as floating-point numbers.
- API errors use a consistent error envelope.
- Service routes require server-to-server authentication. Liveness can remain unauthenticated; readiness policy is configured by deployment.

## 2. Authentication

Protected routes require:

    Authorization: Bearer <SYNCINIT_SERVICE_TOKEN>

The token is stored only in Sync In It server environment and Tune Fetcher server environment. It must never be sent to the browser or mobile client.

The exact credential rotation procedure and production secret names are recorded in OPERATIONS.md. Do not place real credentials in repository files.

## 3. Search compatibility endpoint

### GET /api/search

**Implementation status:** Implemented in Phase 2. The route is protected by the service bearer token.

Purpose: return song candidates from OMMR in the structure expected by the existing Sync In It Lite result parser.

Query parameters:

| Parameter | Required | Meaning |
|---|---|---|
| q | Yes | Search text; title may be supplied without artist |
| offset | No | Non-negative candidate offset |
| limit | No | Bounded result count; server default and maximum apply |

Upstream OMMR request:

    GET {OMMR_BASE_URL}/v1/search?q=...&sources=applemusic,ytmusic&page=...&limit=...

Normalize the OMMR result list into the current Sync In It-compatible shape:

    {
      "data": {
        "tracks": {
          "items": [
            {
              "id": 82736412,
              "title": "Alfaaz",
              "name": "Alfaaz",
              "performer": { "name": "Artist Name" },
              "artist": "Artist Name",
              "album": { "name": "Album Name" },
              "duration": 218000,
              "image": "https://provider-artwork.example/cover.jpg"
            }
          ]
        }
      }
    }

Fields that OMMR does not provide must be omitted or null according to the response schema; never fabricate artist, album, duration or artwork.

The numeric id is a short-lived, cryptographically random Tune Fetcher result reference chosen to remain compatible with the existing frontend's numeric ID handling and JavaScript safe-integer range. It is not an OMMR canonical ID, YouTube ID or provider-native ID. Internally it maps to a normalized candidate record in Redis under a Tune Fetcher key and expires after SEARCH_RESULT_TTL_SECONDS (900 seconds by default).

The current Sync In It result parser reads data.tracks.items and then sends the selected id to the room service. Keep that shape stable unless the Sync In It frontend is updated in the same coordinated change.

Offset is page-aligned in v1: offset must be a multiple of limit. Tune Fetcher maps it to OMMR's page parameter. Non-aligned offsets return 400 invalid_offset. The normal Sync In It search path begins at offset=0.

## 4. Recording resolution policy

Phase 2 implements the OMMR resolution adapter as an application service used by the Phase 3 download-job workflow. It is not currently exposed as a separate public HTTP route.

The service calls OMMR /v1/resolve with the selected candidate's artist and title, optional album, and the configured source list. It consumes track.identity_status and track.extensions.platform_links.platforms.

| OMMR identity_status | Tune Fetcher v1 handling |
|---|---|
| verified | Accept |
| strong | Accept |
| probable | Require explicit confirmation before enqueueing a download |
| weak or missing | Reject |

A resolved candidate must also include platforms.ytmusic with a valid 11-character video ID and an HTTPS URL on music.youtube.com in the /watch?v=VIDEO_ID form. The returned link ID and URL video ID must match. Tune Fetcher does not infer a link from track.ids, title search, channel name or a generic YouTube URL. If OMMR provides a corresponding youtube URL with the same video ID, it is retained as optional metadata; extraction uses the accepted ytmusic URL.

This policy uses OMMR's own identity classification; Tune Fetcher does not calculate a second match score or ranking.

## 5. Download job API

### POST /v1/downloads

Creates a download job for a previously returned search result reference.

Request:

    {
      "result_id": 82736412,
      "format": "mp3",
      "confirm_probable": false,
      "authorized_use": true
    }

Rules:
- result_id must refer to an unexpired search result.
- format must be mp3 in v1.
- the API retrieves the selected candidate context from Redis.
- the API calls OMMR /v1/resolve using artist and title, with album context when available and sources=applemusic,ytmusic.
- the API requires an accepted identity result and a usable accepted YouTube Music platform link.
- `confirm_probable` defaults to false. OMMR `verified` and `strong` identities may proceed; `probable` identities require explicit `confirm_probable: true`; `weak` or missing identity status is rejected.
- the API enqueues a job only after successful resolution.
- the client cannot supply or override the source URL.
- `authorized_use` is required and must be `true`; it is an explicit client attestation that the requesting user owns or is authorized to download the content. It is not an independent rights verification.
- support an `Idempotency-Key` header (1–128 characters from letters, digits, dot, underscore, colon or hyphen) for safe client retries. Reusing the same key and payload returns the original job; reusing it with a different payload returns 409.

Response: HTTP 202 Accepted

    {
      "job_id": "01J...opaque",
      "status": "queued",
      "status_url": "/v1/downloads/01J...opaque"
    }

No-match, unaccepted identity, unconfirmed probable identity and missing YouTube Music link results return a stable conflict/unprocessable response; they do not enqueue an extraction.

### GET /v1/downloads/{job_id}

Returns the current state:

    {
      "job_id": "01J...opaque",
      "status": "running",
      "progress": null,
      "created_at": "2026-12-20T12:00:00Z",
      "updated_at": "2026-12-20T12:00:12Z"
    }

Terminal completed response:

    {
      "job_id": "01J...opaque",
      "status": "completed",
      "artifact": {
        "format": "mp3",
        "content_type": "audio/mpeg",
        "size_bytes": 6842150,
        "duration_seconds": 218,
        "expires_at": "2026-12-20T13:00:00Z"
      },
      "file_url": "/v1/downloads/01J...opaque/file"
    }

The API must not expose local filesystem paths, R2 credentials, internal object keys, raw yt-dlp output or signed URLs in JSON responses, job metadata responses or logs. A signed URL is emitted only as the authenticated file route's redirect `Location` header. Job IDs are 32-character lowercase hexadecimal identifiers.

### GET /v1/downloads/{job_id}/file

Downloads the completed artifact through the configured storage adapter. With local storage, the authenticated API streams the file using `FileResponse`. With R2, the authenticated API verifies that the object exists and responds with HTTP 307 to a presigned R2 GET URL. The URL lifetime is the smaller of `ARTIFACT_DOWNLOAD_URL_TTL_SECONDS` and the remaining artifact lifetime; it defaults to 60 seconds and is never longer than the artifact's configured TTL. The bucket remains private.

The object key is internal job metadata and is never included in API responses. The route returns a conflict while the job is not completed and an expired/unavailable response when the artifact has expired or has already been removed.

### DELETE /v1/downloads/{job_id}

Requests cancellation. Queued jobs are marked cancelled and revoked from RQ where possible. Running jobs receive a Redis cancellation signal; the worker terminates the yt-dlp/FFmpeg process group and the per-job temporary directory is removed. Cancellation is best-effort once final artifact promotion has completed.

## 6. Health endpoints

| Route | Purpose |
|---|---|
| GET /healthz | Process liveness; no external dependency guarantee |
| GET /readyz | API can reach Redis and the configured local/R2 artifact storage; OMMR readiness is reported separately or with a bounded probe |

Health responses must not expose environment values, secrets or internal network details.

## 7. Job state machine

    queued -> running -> completed
                     -> failed
    queued -> cancelled
    running -> cancelled

Terminal states are completed, failed and cancelled. A retry creates a new attempt or a new job according to idempotency policy; a completed job must not be silently reprocessed.

## 8. Standard error envelope

    {
      "error": {
        "code": "result_reference_expired",
        "message": "The selected search result has expired. Search again.",
        "request_id": "req_..."
      }
    }

Messages are safe for clients. Detailed provider and process diagnostics are logged server-side with secrets and URLs redacted.

## 9. Error mapping

| HTTP | Error examples | Client behavior |
|---|---|---|
| 400 | invalid query, malformed ID, unsupported format, invalid idempotency key | Correct request |
| 401 | missing or invalid service token | Fix service authentication |
| 403 | client not permitted for operation | Do not retry without authorization |
| 404 | unknown job/result reference | Search again or verify ID |
| 409 | no accepted match, probable confirmation required, idempotency conflict, terminal job, file not ready | Show a specific state |
| 413 | configured output/request limit exceeded | Reject or choose supported input |
| 422 | missing accepted YouTube link or unsupported resolution outcome | Ask user to choose another candidate |
| 429 | service or client rate limit | Bounded retry with backoff |
| 502 | OMMR/provider or storage upstream failure | Retry only when transient |
| 503 | required dependency unavailable, queue full or idempotency reservation pending | Retry later with the same idempotency key where applicable |
| 504 | OMMR resolution or bounded operation timeout | Retry with a new request only where safe |

The exact status code for OMMR no-match versus identity rejection must be implemented consistently and tested before the first release. Do not treat a valid no-match as an internal server error.

## 10. Compatibility and migration

- /api/search is retained to reduce frontend changes.
- The current Sync In It room service also expects a synchronous /api/track?id=... URL contract. Tune Fetcher v1 intentionally uses asynchronous download jobs instead of pretending extraction is an immediate provider lookup.
- The Sync In It /music/add server handler must be updated to create/poll a Tune Fetcher job before importing audio.
- Do not set the existing PROVIDER_URL to Tune Fetcher and assume the old /api/track contract is satisfied.
- A blocking compatibility shim is not part of v1.
