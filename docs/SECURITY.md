# Security and Authorized-Use Baseline

**Status:** Frozen v1 security requirements  
**Implementation status:** Phases 1–4 implement service authentication, OMMR-only source selection, worker-side URL revalidation, explicit authorization attestation, bounded subprocess execution, local/R2 storage adapters, signed artifact redirects and expiry cleanup. Production rate limiting, full network egress restrictions and container hardening remain open.

## 1. Security objectives

- Only authenticated Sync In It server-side clients can use protected Tune Fetcher routes.
- Search result references cannot be used to extract arbitrary URLs.
- Only accepted OMMR resolution links can reach the extractor.
- Extraction processes have bounded time, CPU, memory, file size and concurrency.
- Temporary artifacts and signed URLs expire.
- Secrets and diagnostic output are not exposed to clients or logs.
- Audio processing is limited to content the requesting user owns or is authorized to download.

## 2. Authentication and authorization

- Protect search and download routes with a server-to-server bearer token.
- Store the token in server-side secret configuration only.
- Compare credentials safely; do not log the supplied token.
- Use different credentials for local development, staging and production.
- Define a rotation process and support overlapping old/new credentials during controlled rotation if required.
- Do not add user accounts or client-side API keys in v1.
- Health endpoint exposure must be reviewed per deployment; readiness must not reveal dependency addresses or secrets.

## 3. Source URL policy and SSRF protection

The client submits a result reference, never an arbitrary URL. The download request must also set `authorized_use: true`, attesting that the requesting user owns or is authorized to download the selected content. This attestation is not treated as independent rights verification.

The API must:
1. Load the stored OMMR candidate reference.
2. Resolve it through the configured OMMR instance.
3. Require an accepted YouTube Music / YouTube link in OMMR's platform-link result.
4. Parse and validate the URL scheme and host against the supported YouTube URL patterns used by the integration.
5. Reject credentials in URLs, unexpected schemes, local hosts, IP-literal hosts and non-YouTube source hosts.
6. Pass only the validated URL to the worker.

The worker must use safe outbound networking. Block private, loopback, link-local and cloud metadata destinations at the network/container level where practical. Re-check redirects and resolved destinations as supported by the extractor/network policy. Do not expose a generic URL fetch or proxy endpoint.

Do not add Google Search or arbitrary YouTube title search as a fallback when OMMR has no accepted result.

## 4. Extraction process isolation

- Run yt-dlp and FFmpeg in a dedicated worker container, not the API process.
- Use an unprivileged OS user.
- Use a dedicated per-job temporary directory.
- Use explicit subprocess arguments; never interpolate a shell command.
- Set a hard job timeout and terminate child process groups on expiry/cancellation.
- Revalidate the accepted OMMR video ID and YouTube Music URL again inside the worker.
- Enforce maximum input duration, output size and disk usage.
- Limit worker concurrency based on memory and CPU budgets.
- Do not mount Docker socket, application source write access or unrelated host directories into the worker.
- Keep the worker's filesystem ephemeral.
- Clean temporary files on success, failure, cancellation and worker restart recovery.

## 5. API abuse controls

- Apply query length and result-count bounds.
- Rate-limit by service identity and route.
- Cap concurrent active download jobs per client.
- Support an idempotency key for job-creation retries and reject mismatched reuse.
- Enforce a configured maximum queue depth before enqueueing.
- Reject unsupported output formats and malformed result IDs.
- Set explicit OMMR timeouts and bounded retries.
- Return 429 or 503 when limits/capacity are exceeded; do not enqueue unlimited work.
- Do not allow users to supply yt-dlp options, cookies, headers, extractor arguments or FFmpeg command fragments.

## 6. Artifact and data protection

- Keep the production R2 bucket private; do not enable public bucket access or custom-domain public delivery.
- Use the configured `artifacts/` prefix and opaque job IDs as object keys; never use raw user filenames as object paths.
- Require the service bearer token at the API file route. For R2, verify object existence and return a short-lived presigned GET redirect whose expiry is capped by the artifact's remaining TTL.
- Keep signed URLs out of JSON, job metadata and logs; use `Cache-Control: private, no-store` and `Referrer-Policy: no-referrer` on the redirect.
- Run exactly one cleanup service instance. It deletes objects at their recorded expiry and old unreferenced objects after a safety grace period.
- Configure the R2 bucket lifecycle rule as a delayed safety net; it does not replace the application's minute-level cleanup.
- Redact signed URLs from logs and error traces.
- Do not cache permanent audio files.
- Do not place audio artifacts in GitHub releases, public static hosting or a public bucket.
- Do not persist provider cookies/session files unless a future reviewed decision explicitly requires them. Such credentials are not part of v1.

## 7. Logging and observability

Allowed operational fields:
- request ID;
- job ID;
- authenticated service identity label;
- normalized result reference;
- sanitized error code;
- provider operation and duration;
- extraction duration, output byte count and format;
- worker attempt number.

Never log:
- bearer tokens or authorization headers;
- provider cookies;
- signed object URLs;
- complete raw subprocess output without redaction;
- private user data not needed for operations.

## 8. Authorized-use boundary

Tune Fetcher is not a DRM circumvention or access-control bypass service.

It must only process audio that the requesting user owns or is otherwise authorized to download. A public YouTube URL, an OMMR match, a preview URL or an accepted platform link does not automatically grant permission to download, convert, retain or redistribute the audio.

No feature may bypass DRM, subscription restrictions, private-video controls, account controls or other technical access restrictions. Product owners must review applicable provider terms and copyright requirements before enabling production use.

The decision not to verify uploader authenticity does not remove the requirement that the requesting user have rights or permission to download the content.

## 9. Security release gates

Before production:
- bearer auth tests pass;
- URL validation and SSRF regression tests pass;
- worker executes unprivileged with bounded resources;
- no secret appears in logs or API responses;
- artifact expiry, R2 private access and signed URL expiry are verified;
- the cleanup process deletes expired objects and preserves active references;
- queue exhaustion and rate limiting are tested;
- container and dependency scans run in CI;
- authorized-use policy is published and reviewed.
