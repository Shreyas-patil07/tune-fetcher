# Audio discovery provider (experimental)

## Why this route exists

Tune Fetcher must not treat a metadata provider as an audio provider. The existing metadata route remains responsible for identifying tracks; this experimental route independently searches an audio catalogue with direct downloadable files and licence metadata.

## Endpoint

`GET /api/audio/search?q=...`

- `q`: required song or recording title, 1–120 characters.
- `limit`: optional result count, 1–20 (default 10).
- Authentication: server-to-server bearer token.

The route searches Openverse using the source filter `wikimedia_audio`. Openverse result records identify Wikimedia with `provider=wikimedia` and `source=wikimedia`. Tune Fetcher currently accepts only:
- the Wikimedia provider/source pair;
- direct HTTPS media URLs on `upload.wikimedia.org`;
- a Commons source page on `commons.wikimedia.org`;
- MP3 files only;
- Openverse catalogue labels `CC0` or `Public Domain Mark`;
- the corresponding Creative Commons deed URL for the returned licence.

The normalized response returns the direct media URL, source page, creator, duration in milliseconds, file size and licence fields. Tune Fetcher does not proxy, transform or persist the file in this experimental route.

## Important limitations

- This is an open-audio catalogue, not a mirror of the commercial YouTube Music catalogue. It will not find every mainstream song.
- Openverse provides anonymous API access subject to rate limits; an optional bearer access token can be configured for authenticated limits.
- Openverse states that it aggregates third-party metadata and does not verify the licensing status of indexed works. The result therefore includes `rights_status=catalog_claim_not_independently_verified`; this is not a legal guarantee. Review the original source page and applicable licence before use.
- Restricting the catalogue query to CC0 or Public Domain Mark is a conservative first pass, not a guarantee that the specific recording is free of all rights claims in every territory or use.
- This route does not use YouTube extraction and does not integrate with the legacy `POST /v1/downloads` worker yet.
- Sync In It has not been changed.

## Configuration

- `OPENVERSE_API_TOKEN`: optional bearer access token (not the Openverse client secret).
- `AUDIO_SEARCH_TIMEOUT_SECONDS`: upstream HTTP timeout (default 12).

## Jamendo streaming discovery

`GET /api/audio/jamendo/search?q=...&limit=10` independently queries Jamendo's official tracks API.
It uses the same service bearer token and query limits as the Openverse endpoint.
Set `JAMENDO_CLIENT_ID` as a private environment variable; when absent the route returns 503.

The response includes `stream_url`, track ID, title, artist (`creator`), duration in milliseconds,
source page, Creative Commons licence, and the artist's `download_allowed` flag.
A direct official MP3 `download_url` is returned only if the artist explicitly allows download
and the upstream URL is valid; otherwise it is null. Clients can request the URL directly.
No server-side audio artifact, queue job or offline storage is produced. The flag alone is
not permission for every use. Credit artists, review individual licences and follow
[Jamendo API terms](https://devportal.jamendo.com/api_terms_of_use), including restrictions
on offline access and caching. Commercial usage requires separate review and clearance.

Optional `JAMENDO_SMOKE_TEST=true` runs two fixed catalogue searches at application startup
and checks the first result's stream response headers. It additionally reads one permitted
MP3 download in bounded chunks without storing it, logging only byte count and status.
Default false. Disable after testing.

Jamendo is an independent music catalogue, not a fallback for arbitrary commercial songs.
The existing Openverse route and YouTube metadata/worker flow are unchanged.
