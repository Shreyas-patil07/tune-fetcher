# Discovery and External Prerequisite Register

This register separates unresolved external requirements from frozen engineering decisions. An open item does not silently change the v1 architecture.

## Open items

| ID | Question / prerequisite | Why it matters | Owner | Required before |
|---|---|---|---|---|
| DISC-001 | What licence or written permission covers OMMR source use? | Current OMMR repository has no root code licence. | Project owner / OMMR maintainer | Self-hosting, forking, vendoring or redistribution |
| DISC-002 | Where will the authorized OMMR HTTP instance run? | Tune Fetcher needs an OMMR base URL; no official hosted endpoint is assumed. | Project owner | Live provider integration |
| DISC-003 | Are Apple Music and YouTube Music provider paths available from the selected OMMR deployment and region? | OMMR provider access is upstream-dependent and can change. | Backend owner | Live search acceptance |
| DISC-004 | What content categories and rights basis are allowed for audio extraction? | Public availability does not grant download or redistribution rights. | Product owner | Production extraction |
| DISC-005 | Which hosting plan will run API and worker continuously enough for the required job duration? | Serverless/short-lived request hosting is not suitable for a long-running worker. | Project owner | Production deployment |
| DISC-006 | Is Cloudflare R2 the final production artifact store, and what account/bucket/retention settings apply? | Storage credentials, region/endpoint and lifecycle policy are deployment-specific. | Operations owner | Production artifact storage |
| DISC-007 | What service-token rotation procedure will be used between Sync In It and Tune Fetcher? | Both services need a server-only shared authentication credential. | Security/operations owner | Staging integration |
| DISC-008 | What maximum audio duration, output size, worker concurrency and job timeout are acceptable? | These limits control cost and resource abuse. | Product/operations owner | Worker production rollout |
| DISC-009 | What artifact TTL and maximum time between job completion and Sync In It import are required? | Defines signed URL expiry and cleanup timing. | Product/operations owner | Production rollout |
| DISC-010 | What exact Sync In It import timeout and user progress behavior will be accepted? | Room service must wait for async extraction without creating partial tracks. | Sync In It owner | Integration PR |

## Confirmed technical constraints

- Tune Fetcher v1 is an independent API.
- OMMR is an external metadata/identity dependency.
- Search sources for v1 are Apple Music and YouTube Music.
- No Google Search, uploader-authenticity check or custom ranker is planned.
- Audio extraction is asynchronous through RQ/Redis.
- Sync In It owns the queue and playback protocol.
- SQL database and permanent audio library are not needed in v1.

## OMMR licensing note

The current OMMR README explicitly says that the checkout has no root code LICENSE file and that the earlier MIT badge did not establish a licence grant. This is an access/reuse prerequisite, not a reason to invent a replacement identity engine.

Until DISC-001 and DISC-002 are resolved:
- implement the OMMR adapter interface;
- use synthetic response fixtures;
- test error/no-match/matched payloads;
- do not copy upstream OMMR code;
- do not claim live OMMR integration is verified.

## Closure rules

When an item is resolved:
1. Record the decision or evidence in the relevant document.
2. Add an ADR if the result changes the frozen stack or architecture.
3. Update the roadmap and integration contract if implementation work changes.
4. Keep credentials and private documents out of this repository.
