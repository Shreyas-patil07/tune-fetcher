# Product Requirements Document

**Product:** Tune Fetcher  
**Release target:** v1  
**Status:** Frozen functional scope; implementation pending

## 1. Purpose

Tune Fetcher is an API-first service that turns a song title into a matched recording and, when an authorized source is available, a downloadable audio artifact.

It is designed first for integration with Sync In It. The Sync In It user searches by song name, selects a candidate and adds the resulting audio to a shared listening queue.

## 2. Problem statement

A user should not need to search manually for a video URL, copy it, paste it into a downloader and then upload the audio into Sync In It.

Tune Fetcher centralizes:
- music discovery through OMMR-supported metadata providers;
- recording identity resolution through OMMR;
- retrieval of the accepted YouTube Music / YouTube link;
- asynchronous audio extraction and conversion;
- temporary audio-file delivery.

## 3. Product principles

1. **Title-first experience:** the user enters a music title. Artist and other metadata are obtained from selected results or OMMR.
2. **Identity, not uploader authenticity:** the system aims to identify the same recording across provider records. It does not add official-channel verification.
3. **Reuse OMMR:** do not build Google Search integration, an independent ranking engine, audio fingerprint matching or a second identity resolver in v1.
4. **API-first:** Tune Fetcher has no standalone user-facing frontend in v1.
5. **Asynchronous extraction:** long-running extraction is a background job, not work performed inside the HTTP request process.
6. **Temporary output:** generated artifacts expire; permanent music hosting is out of scope.
7. **Authorized use:** extraction is limited to content the requesting user owns or is authorized to download.

## 4. Users and system actors

| Actor | Responsibility |
|---|---|
| Sync In It user | Enters a title and selects a matching result |
| Sync In It frontend | Displays results and download/import progress |
| Sync In It room service | Authenticated server-to-server client; imports audio into a room |
| Tune Fetcher API | Validates requests, calls OMMR and creates download jobs |
| OMMR | Searches provider catalogues and resolves recording identity |
| Tune Fetcher worker | Runs yt-dlp and FFmpeg for accepted jobs |
| Temporary object storage | Holds completed audio artifacts until expiry |

There is no Tune Fetcher account system in v1. API clients are trusted service identities authenticated server-to-server.

## 5. In-scope functional requirements

### Search and candidate selection

- **FR-001:** Accept a non-empty music title query.
- **FR-002:** Search OMMR using the v1 configured sources: Apple Music and YouTube Music.
- **FR-003:** Return a bounded list of candidates with title, artist(s), album, duration, artwork and available provider identifiers when supplied.
- **FR-004:** Assign each candidate a Tune Fetcher opaque result reference. Do not expose an arbitrary provider ID as the Tune Fetcher reference.
- **FR-005:** Store the minimum candidate context needed for resolution in Redis with a defined TTL.
- **FR-006:** Support pagination only within the bounded candidate list supported by OMMR. Do not claim a globally exhaustive catalogue.

### Resolution

- **FR-010:** Resolve a selected candidate using artist and title, with album context where available.
- **FR-011:** Use OMMR's identity result and accepted platform links. Do not independently rank or force-merge results.
- **FR-012:** Require an accepted OMMR resolution and a usable YouTube Music / YouTube link before creating an extraction job.
- **FR-013:** Preserve the distinction between a no-match result, provider failure and service failure.
- **FR-014:** Do not verify whether the uploader is an official artist, label or distributor account.

### Audio processing

- **FR-020:** Accept a Tune Fetcher result reference, not an arbitrary URL, when creating a download.
- **FR-021:** Create an asynchronous job and return its job ID.
- **FR-022:** Extract audio using yt-dlp and perform conversion using FFmpeg when requested.
- **FR-023:** Support MP3 as the initial v1 output format. Additional formats require an explicit decision and tests.
- **FR-024:** Verify that the output exists, is non-empty, has the requested format and passes FFprobe inspection.
- **FR-025:** Enforce configured duration, output-size, execution-time and worker-concurrency limits.
- **FR-026:** Make job status observable as queued, running, completed, failed or cancelled.
- **FR-027:** Provide a short-lived download URL for a completed artifact.
- **FR-028:** Expire artifacts and job metadata automatically.
- **FR-029:** Make retries bounded and safe. A retry must not create unbounded duplicate artifacts.

### Integration and operations

- **FR-030:** Expose an OMMR-backed search response compatible with Sync In It's current result-rendering shape or document the required client adapter.
- **FR-031:** Expose asynchronous job routes for new integrations.
- **FR-032:** Authenticate Sync In It using a server-to-server credential.
- **FR-033:** Expose liveness and readiness checks.
- **FR-034:** Log request IDs, job IDs, durations, result outcomes and sanitized errors without logging credentials or signed URLs.

## 6. Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-001 | Search and download orchestration are separated from worker execution. |
| NFR-002 | API and worker processes can be deployed and scaled independently. |
| NFR-003 | API contracts are versioned and documented. |
| NFR-004 | Search references, job state and artifacts have explicit TTLs. |
| NFR-005 | All outbound destinations are controlled; arbitrary URL fetching is prohibited. |
| NFR-006 | The API is usable by web, Android and iOS clients through the Sync In It backend. |
| NFR-007 | Unit and contract tests do not depend on live upstream providers. |
| NFR-008 | Production deployment uses HTTPS, private credentials and non-public object storage. |

## 7. User journey

1. User enters a music title such as Alfaaz.
2. Sync In It asks Tune Fetcher for candidates.
3. User selects a candidate.
4. Tune Fetcher resolves the recording through OMMR.
5. Tune Fetcher confirms that OMMR returned an accepted YouTube-related platform link.
6. Sync In It submits a download job.
7. A worker extracts and validates the requested audio format.
8. Sync In It obtains the completed file and imports it into the selected room.
9. Sync In It performs its existing queue-readiness and synchronized-playback workflow.

A no-match, missing YouTube link, unauthorized source, provider outage or failed extraction must produce an explicit failure state. The system must not silently substitute a similarly named recording.

## 8. Out of scope for v1

- A separate Tune Fetcher frontend or mobile app.
- Google Search or web-wide crawling.
- Official uploader/channel verification.
- A custom music matching or ranking engine.
- Audio fingerprinting or acoustic similarity matching.
- Lyrics, playlists, artist biographies or recommendations.
- Permanent music-library storage or public audio hosting.
- User accounts, subscriptions, payments or per-user libraries.
- DRM removal, access-control circumvention or private-content extraction.
- Kubernetes, microservices beyond the API/worker boundary, PostgreSQL or a data warehouse.

## 9. Release acceptance

Tune Fetcher v1 is acceptable when:
- a title-only search returns bounded OMMR candidates;
- a selected candidate can be resolved without a custom identity engine;
- an accepted YouTube link can be passed to a worker without user-pasted URLs;
- authorized test media can be processed into a valid MP3;
- the asynchronous job lifecycle and artifact expiry work;
- Sync In It can import the completed audio without changing its room playback protocol;
- authentication, resource limits, error handling and CI gates pass;
- OMMR licensing/hosting and all external usage prerequisites are resolved.

## 10. Assumptions and constraints

OMMR's current repository has no root code licence. Until the maintainer grants a licence or permission, Tune Fetcher must not copy, vendor, fork or redistribute OMMR source. The integration will be developed against a mock HTTP contract until a lawful OMMR instance is available.

A YouTube URL or preview URL is not, by itself, permission to download or redistribute audio. The service must be used only for authorized content.
