# Sync In It Integration

**Integration target:** Sync In It Lite first; native Android/iOS may consume the same room-service path later.  
**Status:** Frozen responsibility split; code changes are planned.

## 1. Repository relationship

- Tune Fetcher: https://github.com/Shreyas-patil07/tune-fetcher
- Sync In It: https://github.com/Shreyas-patil07/Sync-in-it

Tune Fetcher is an independent API. Sync In It owns the UI, room state, host authentication, shared queue, audio delivery to speakers and synchronized playback.

Tune Fetcher must not be imported as a Python package into Sync In It or hosted inside its room/signaling process.

## 2. Current Sync In It baseline inspected

The current Sync In It README and Lite architecture describe:
- React + TypeScript browser frontend;
- Node.js service in browser-signaling;
- Render deployment for the room service;
- Vercel deployment for the frontend;
- HTTP for media upload/download and WebSocket for room state/playback control;
- host upload and shared source file, with each speaker downloading and decoding locally.

The current room service exposes:
- GET /music/search via configured PROVIDER_URL /api/search;
- POST /music/add/{roomCode}, which currently requests PROVIDER_URL /api/track?id=... and expects an immediate stream URL in the response;
- host authorization on import;
- in-memory room media storage with current 40 MB per-track and 140 MB per-room limits.

References:
- https://github.com/Shreyas-patil07/Sync-in-it/blob/main/docs/Lite.md
- https://github.com/Shreyas-patil07/Sync-in-it/blob/main/browser-signaling/server.mjs
- https://github.com/Shreyas-patil07/Sync-in-it/blob/main/frontend/src/browser/BeatSyncRoom.tsx

The old immediate /api/track flow is not compatible with an asynchronous extraction worker without a room-service change.

## 3. Required integration contract

### Search

**Tune Fetcher side:** Implemented in Phase 2 on `feat/phase-1-foundation`. The endpoint is `GET /api/search?q=...`, protected by a server-to-server bearer token. It returns `data.tracks.items` and a numeric temporary result reference. No Sync In It code has been changed yet.



Keep the existing browser UI search behavior initially.

1. Frontend sends its existing search request to Sync In It room service.
2. Room service calls Tune Fetcher GET /api/search?q=...
3. Tune Fetcher searches YouTube Music, cross-checks Apple catalogue metadata, and maps candidates to data.tracks.items.
4. Each returned item contains a numeric, temporary Tune Fetcher id.
5. The selected item id is passed back to the room service.

The service-to-service API token must be attached by the Node.js server. It must never be embedded in Vite build variables or frontend JavaScript.

### Add to queue

Update the existing room-service implementation behind POST /music/add/{roomCode}. Keep the browser-facing endpoint and request shape stable where possible.

1. Validate the room code and host token exactly as the current room service does.
2. Validate the numeric Tune Fetcher result reference received from the selected search item.
3. Call Tune Fetcher POST /v1/downloads with result_id and format=mp3.
4. Poll GET /v1/downloads/{job_id} at a bounded interval, with a total deadline and backoff.
5. On completion, fetch GET /v1/downloads/{job_id}/file using server-side credentials.
6. Enforce Sync In It's own content-type, per-track and per-room size limits.
7. Create the existing room audio object and track metadata using the normal room-service path.
8. Broadcast track-added and, when applicable, track-selected using existing room events.
9. Return the normal successful add response to the frontend.

If the job fails, expires, is cancelled or exceeds the room-service deadline, return a sanitized error and do not add a partial track.

## 4. What remains unchanged in Sync In It

- User interface ownership remains in Sync In It.
- Host/Speaker room roles and room authorization remain in Sync In It.
- Shared queue ownership remains in Sync In It.
- Upload and media storage lifecycle for room members remain in Sync In It.
- WebSocket room state and playback messages remain unchanged.
- Readiness gating and clock scheduling remain unchanged.
- Each speaker still loads/decodes the same shared audio source and follows the existing playback schedule.

Tune Fetcher must not implement a parallel room queue, room protocol or playback scheduler.

## 5. Service configuration

Sync In It room service configuration will add:
- TUNE_FETCHER_BASE_URL: HTTPS origin of Tune Fetcher.
- TUNE_FETCHER_API_TOKEN: server-only bearer token.
- TUNE_FETCHER_POLL_INTERVAL_MS: bounded polling interval.
- TUNE_FETCHER_JOB_TIMEOUT_MS: maximum time a room import may wait for extraction.

Tune Fetcher configuration will include:
- SYNCINIT_SERVICE_TOKEN: matching server-side credential.
- MUSIC_SEARCH_SOURCES: configured built-in providers (`applemusic,ytmusic`).
- MUSIC_SEARCH_COUNTRY: Apple storefront country code.
- REDIS_URL: queue and transient state.
- artifact-storage settings.

Do not expose these values to the browser or commit them to Git.

## 6. Failure handling

- Search failure displays a provider-unavailable state; it must not create an empty success response.
- Expired result reference requires the user to search again.
- No accepted catalog match requires a user-visible no-match or confirmation state.
- Download failure must not add a room track.
- Sync In It upload/import failure must not mark the Tune Fetcher job as a failed extraction; extraction and room import are separate outcomes.
- A room closing while extraction is in progress should stop polling and request cancellation where practical.
- Duplicate add requests must use an idempotency key derived from the room/import request, not simply re-run extraction.

## 7. Coordination and release order

1. Implement Tune Fetcher search and built-in provider contract fixtures.
2. Implement job API and worker behind fixtures.
3. Add a staging Tune Fetcher deployment with service authentication.
4. Update Sync In It room-service import orchestration.
5. Test browser search, candidate selection, async job polling and room import.
6. Verify the existing multi-device readiness and playback workflow after import.
7. Update native clients only if they need a direct new UI; they can continue using the room-service boundary.

Tune Fetcher v1 is not integrated merely because PROVIDER_URL is configured. The asynchronous job flow in the room service is a required change.
