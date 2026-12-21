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
