# API Contract

**API baseline:** v1  
**Status:** Frozen contract design; no routes are implemented yet.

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

The numeric id is a short-lived Tune Fetcher result reference chosen to remain compatible with the existing frontend's numeric ID handling. It is not a YouTube ID or a provider's native ID. Internally it maps to a stored candidate record in Redis. The reference must be unpredictable, scoped to the authenticated client where practical, and expire.

The current Sync In It result parser reads data.tracks.items and then sends the selected id to the room service. Keep that shape stable unless the Sync In It frontend is updated in the same coordinated change.

## 4. Download job API

### POST /v1/downloads

Creates a download job for a previously returned search result reference.

Request:

    {
      "result_id": 82736412,
      "format": "mp3"
    }

Rules:
- result_id must refer to an unexpired search result.
- format must be mp3 in v1.
- the API retrieves the selected candidate context from Redis.
- the API calls OMMR /v1/resolve using artist and title, with album context when available and sources=applemusic,ytmusic.
- the API requires an accepted identity result and a usable accepted YouTube Music / YouTube platform link.
- the API enqueues a job only after successful resolution.
- the client cannot supply or override the source URL.
- support an Idempotency-Key header for safe client retries.

Response: HTTP 202 Accepted

    {
      "job_id": "01J...opaque",
      "status": "queued",
      "status_url": "/v1/downloads/01J...opaque"
    }

No-match, unaccepted identity and missing YouTube-link results return a stable conflict/unprocessable response; they do not enqueue an extraction.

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

The API must not expose local filesystem paths, storage credentials, raw yt-dlp output or signed object-store credentials.

### GET /v1/downloads/{job_id}/file

Downloads the completed artifact. The implementation may stream the bytes through the API or issue a short-lived redirect to the private object URL. The public behavior is that an authenticated client receives the file or a documented redirect; the client must not rely on the internal storage provider.

This endpoint returns a conflict while the job is not completed and an expired/not-found response once the artifact TTL has elapsed.

### DELETE /v1/downloads/{job_id}

Requests cancellation. Queued jobs should be revoked where possible. Running yt-dlp/FFmpeg processes must receive a controlled termination signal and have temporary files cleaned. Cancellation is best-effort once the external process has started.

## 5. Health endpoints

| Route | Purpose |
|---|---|
| GET /healthz | Process liveness; no external dependency guarantee |
| GET /readyz | API can reach required Redis and storage dependencies; OMMR readiness is reported separately or with a bounded probe |

Health responses must not expose environment values, secrets or internal network details.

## 6. Job state machine

    queued -> running -> completed
                     -> failed
    queued -> cancelled
    running -> cancelled

Terminal states are completed, failed and cancelled. A retry creates a new attempt or a new job according to idempotency policy; a completed job must not be silently reprocessed.

## 7. Standard error envelope

    {
      "error": {
        "code": "result_reference_expired",
        "message": "The selected search result has expired. Search again.",
        "request_id": "req_..."
      }
    }

Messages are safe for clients. Detailed provider and process diagnostics are logged server-side with secrets and URLs redacted.

## 8. Error mapping

| HTTP | Error examples | Client behavior |
|---|---|---|
| 400 | invalid query, malformed ID, unsupported format | Correct request |
| 401 | missing or invalid service token | Fix service authentication |
| 403 | client not permitted for operation | Do not retry without authorization |
| 404 | unknown job/result reference | Search again or verify ID |
| 409 | no accepted match, job already terminal, not ready to download | Show a specific state |
| 413 | configured output/request limit exceeded | Reject or choose supported input |
| 422 | missing accepted YouTube link or unsupported resolution outcome | Ask user to choose another candidate |
| 429 | service or client rate limit | Bounded retry with backoff |
| 502 | OMMR/provider or storage upstream failure | Retry only when transient |
| 503 | required dependency unavailable or queue capacity exhausted | Retry later |
| 504 | OMMR resolution or bounded operation timeout | Retry with a new request only where safe |

The exact status code for OMMR no-match versus identity rejection must be implemented consistently and tested before the first release. Do not treat a valid no-match as an internal server error.

## 9. Compatibility and migration

- /api/search is retained to reduce frontend changes.
- The current Sync In It room service also expects a synchronous /api/track?id=... URL contract. Tune Fetcher v1 intentionally uses asynchronous download jobs instead of pretending extraction is an immediate provider lookup.
- The Sync In It /music/add server handler must be updated to create/poll a Tune Fetcher job before importing audio.
- Do not set the existing PROVIDER_URL to Tune Fetcher and assume the old /api/track contract is satisfied.
- A blocking compatibility shim is not part of v1.
