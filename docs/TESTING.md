# Testing Strategy

**Status:** Frozen v1 quality baseline  
**Implementation status:** Tests are not yet implemented.

## 1. Quality objectives

Tests must demonstrate that:
- OMMR data is interpreted without inventing metadata or identity links;
- only accepted YouTube-related links can reach the extractor;
- jobs transition predictably and terminate;
- generated files are valid, correctly formatted and temporary;
- Sync In It can import completed artifacts without breaking room behavior;
- API errors and failure paths are stable and safe.

## 2. Test layers

### Unit tests

Test independently:
- query validation and result normalization;
- opaque result reference generation and expiry;
- OMMR response parsing and no-match outcomes;
- accepted platform link selection;
- URL validation and rejection cases;
- job state transitions and idempotency;
- output validation and storage key generation;
- error mapping and redaction.

Unit tests must not call live OMMR, YouTube, Apple Music, Redis or R2.

### Contract tests

Use recorded/synthetic fixtures matching the documented OMMR API contract:
- /v1/search with valid results;
- empty search results;
- partial provider availability;
- /v1/resolve with a matched track;
- /v1/resolve with track=null;
- accepted YouTube Music link;
- no accepted YouTube link;
- provider failure and timeout;
- malformed or incomplete payloads.

Fixtures must be minimal and contain no private user data, cookies or credentials. Tests must preserve unknown/missing fields as unknown rather than inventing values.

### API integration tests

Run FastAPI against test Redis and fake OMMR/storage adapters. Verify:
- authentication required on protected routes;
- search returns the Sync In It-compatible envelope;
- result references expire;
- invalid result IDs are rejected;
- no-match does not enqueue a worker job;
- accepted result creates exactly one job for an idempotent request;
- status and file endpoints enforce ownership/client scope;
- rate limits and capacity limits return correct errors;
- signed URLs and secrets are not returned in logs.

### Worker integration tests

Use a controlled authorized media fixture or local media file to test:
- RQ job pickup;
- temporary working directory creation;
- FFmpeg conversion to MP3;
- FFprobe validation;
- upload to test storage;
- completed job metadata;
- local file cleanup after success and failure;
- timeout/cancellation and process termination;
- retry behavior and duplicate prevention.

Do not make CI depend on downloading arbitrary public YouTube content. Live extraction tests belong in a controlled manual smoke-test process using content the project is authorized to process.

### Sync In It contract and end-to-end tests

In a staging environment:
1. Search a known title from Lite.
2. Verify the candidate metadata and selected reference.
3. Submit the async download job through the room service.
4. Verify progress and terminal status handling.
5. Retrieve the MP3 through the service-to-service file route.
6. Verify the room server enforces its size/content-type limits.
7. Confirm the track enters the existing shared queue.
8. Confirm all connected clients load the same source.
9. Confirm readiness and scheduled playback still work.
10. Confirm extraction failure never creates a room track.

## 3. OMMR test fixtures

Do not couple tests to every optional OMMR response field. The adapter should depend only on the fields needed for:
- candidate title;
- artist names;
- album where available;
- duration;
- artwork URL where available;
- provider IDs;
- canonical identity result;
- accepted YouTube Music / YouTube platform link.

Use the current OMMR API docs as the upstream reference:
- https://github.com/Wilooper/OpenMusicMetadataResolver-OMMR/blob/main/docs/api/search.md
- https://github.com/Wilooper/OpenMusicMetadataResolver-OMMR/blob/main/docs/api/resolve.md
- https://github.com/Wilooper/OpenMusicMetadataResolver-OMMR/blob/main/docs/PLATFORM_LINKS.md

OMMR's own API may evolve. Fixtures should be versioned and contract changes reviewed rather than silently accepted.

## 4. Failure and resilience tests

Required scenarios:
- OMMR returns 429, 5xx, malformed JSON or timeout.
- Redis becomes unavailable before enqueue.
- Worker dies while processing.
- yt-dlp exits non-zero.
- FFmpeg produces no output or invalid output.
- storage upload fails.
- artifact expires before fetch.
- cancellation occurs while queued and while running.
- client retries the same idempotency key.
- room service times out after extraction completes.
- a duplicate add request arrives.
- storage cleanup runs while a file request is in progress.

Retries must be bounded and limited to transient failures. Do not retry invalid input, no-match or policy rejection.

## 5. CI gates

Required GitHub Actions checks:
1. install from uv.lock;
2. Ruff format check;
3. Ruff lint;
4. Python type checks where configured;
5. Pytest unit and contract suites;
6. API integration tests using service containers;
7. Docker build for API/worker image;
8. secret and dependency scanning;
9. API schema generation check or OpenAPI contract snapshot.

A passing CI pipeline proves only the listed automated tests. It does not prove that live providers work or that audio is authorized.

## 6. Release gates

Do not release until:
- all CI gates pass;
- OMMR deployment/access and code-use rights are resolved;
- staging search and resolution are verified;
- a controlled authorized extraction succeeds;
- file validity, size limits and expiry are verified;
- Sync In It import and multi-device playback regressions pass;
- authentication, SSRF, worker isolation and abuse tests pass;
- operations and rollback steps are documented.
