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

Purpose: return YouTube Music song candidates in the structure expected by the existing Sync In It Lite result parser, with optional Apple catalogue corroboration.

Query parameters:

| Parameter | Required | Meaning |
|---|---|---|
| q | Yes | Search text; title may be supplied without artist |
| offset | No | Non-negative candidate offset |
| limit | No | Bounded result count; server default and maximum apply |

Built-in provider requests:

    YTMusic.search(query, filter="songs", limit=...)
    GET https://itunes.apple.com/search?term=...&entity=song&country=IN&limit=50

Tune Fetcher returns YouTube Music song candidates. Apple catalogue results are compared against YouTube Music title, artist and duration; a corroborating Apple record adds its provider ID to the candidate. Normalize the local result into the current Sync In It-compatible shape:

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

Fields that a provider does not supply must be omitted or null according to the response schema; never fabricate artist, album, duration or artwork.

The numeric id is a short-lived, cryptographically random Tune Fetcher result reference chosen to remain compatible with the existing frontend's numeric ID handling and JavaScript safe-integer range. It is not a provider-native ID or YouTube ID. Internally it maps to a normalized candidate record in Redis under a Tune Fetcher key and expires after SEARCH_RESULT_TTL_SECONDS (900 seconds by default).

The current Sync In It result parser reads data.tracks.items and then sends the selected id to the room service. Keep that shape stable unless the Sync In It frontend is updated in the same coordinated change.

Offset is page-aligned in v1: offset must be a multiple of limit. Tune Fetcher requests a bounded YouTube Music candidate list (maximum 50 results) and slices the requested page. Non-aligned offsets return 400 invalid_offset. The normal Sync In It search path begins at offset=0.

## 4. Recording resolution policy

Tune Fetcher resolves the selected candidate from the metadata stored in Redis; it does not need a second upstream resolution call.

| Local identity status | Matching evidence | Handling |
|---|---|---|
| strong | Close title and artist agreement with an Apple catalogue record, plus duration difference of at most five seconds | Accept |
| probable | Partial provider agreement, missing Apple corroboration or missing duration evidence | Require explicit confirmation before enqueueing a download |
| weak or missing | Invalid or incomplete candidate metadata | Reject |

A candidate must contain a valid 11-character YouTube Music video ID and an HTTPS URL on `music.youtube.com` in the `/watch?v=VIDEO_ID` form. The URL is constructed from the provider video ID and checked again before enqueueing. Tune Fetcher does not infer a link from arbitrary user input or a generic YouTube URL.

The resolver does not use Google Search, perform official-uploader verification, or run audio fingerprinting. A `strong` status means the available catalogue title, artist and duration fields agree under the local thresholds; it is not acoustic proof that the same master recording or edition was found, and it is not proof of download rights or official-channel authenticity.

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
- the API validates the selected candidate from its server-side Redis reference; no external identity-resolution request is made.
- the API requires an accepted identity result and a usable accepted YouTube Music platform link.
- `confirm_probable` defaults to false. `strong` candidates may proceed; `probable` candidates require explicit `confirm_probable: true`; `weak` or missing identity status is rejected.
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
| GET /readyz | API can reach Redis and the configured local/R2 artifact storage; provider availability is reported separately or with a bounded probe |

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
| 502 | Metadata provider or storage upstream failure | Retry only when transient |
| 503 | required dependency unavailable, queue full or idempotency reservation pending | Retry later with the same idempotency key where applicable |
| 504 | Metadata provider or bounded operation timeout | Retry with a new request only where safe |

A valid no-match must be represented as an empty candidate list, not an internal server error. Provider failures must be separated from a valid no-match.

## 10. Compatibility and migration

- /api/search is retained to reduce frontend changes.
- The current Sync In It room service also expects a synchronous /api/track?id=... URL contract. Tune Fetcher v1 intentionally uses asynchronous download jobs instead of pretending extraction is an immediate provider lookup.
- The Sync In It /music/add server handler must be updated to create/poll a Tune Fetcher job before importing audio.
- Do not set the existing PROVIDER_URL to Tune Fetcher and assume the old /api/track contract is satisfied.
- A blocking compatibility shim is not part of v1.


## 10. Experimental direct audio discovery

### GET /api/audio/search

Searches Openverse independently from the YouTube Music/Apple metadata route. The route currently filters for Wikimedia Commons MP3s catalogued as CC0 or Public Domain Mark and returns a direct `download_url` plus the source page, creator, `duration_ms` and licence metadata.

Query parameters:
- `q`: required title/search query, 1–120 characters.
- `limit`: optional result count, 1–20 (default 10).

The endpoint is server-to-server authenticated. It does not use `result_id`, YouTube Music IDs, Redis, yt-dlp or the RQ download queue. The Openverse query uses `source=wikimedia_audio`; the matching response records identify their provider and source as `wikimedia`.

A result's `rights_status` is `catalog_claim_not_independently_verified`. Openverse aggregates third-party metadata and does not independently verify the rights status of indexed media. Review the original source page and applicable licence before using a result. This experimental catalogue will not contain every commercial recording.

The existing `POST /v1/downloads` endpoint remains unchanged and still uses the legacy YouTube Music/yt-dlp flow. The new endpoint is not yet integrated with Sync In It.

### GET /api/audio/jamendo/search

Authenticated streaming discovery endpoint, with the same `q` and `limit` constraints as
Openverse. Returns `query`, `provider=jamendo`, `items`, `total` (number of accepted results)
and `notice`. Each item contains `id`, `title`, `creator`, `duration_ms`, `provider`,
`format`, `stream_url`, `source_page_url`, `license`, `license_url`, `download_allowed`,
`download_url` (nullable; direct MP3 URL only when explicitly permitted)
and `rights_status`. Clients request the returned download URL directly. The search
route does not retrieve or cache recordings. 503 means Jamendo is not
configured; 502 means upstream error. No changes to existing routes.
