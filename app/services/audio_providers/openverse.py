import logging
from typing import Any
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger("tune_fetcher.audio_providers.openverse")

OPENVERSE_API_URL = "https://api.openverse.org/v1/audio/"
ALLOWED_LICENSES = {"cc0", "pdm"}
ALLOWED_MEDIA_HOSTS = {"upload.wikimedia.org"}
ALLOWED_LANDING_HOSTS = {"commons.wikimedia.org"}
ALLOWED_CREATOR_HOSTS = {"commons.wikimedia.org", "en.wikipedia.org"}


class AudioProviderError(Exception):
    """Base exception for audio discovery providers."""


class AudioProviderUnavailable(AudioProviderError):
    """The upstream audio catalogue cannot be reached."""


class AudioProviderProtocolError(AudioProviderError):
    """The upstream audio catalogue returned an invalid payload."""


def _https_url(value: Any, allowed_hosts: set[str]) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname not in allowed_hosts
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or parsed.fragment
    ):
        return None
    return value


def _normalize_result(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None

    license_code = value.get("license")
    if not isinstance(license_code, str) or license_code.lower() not in ALLOWED_LICENSES:
        return None
    # "wikimedia_audio" is the Openverse source filter value. The result schema
    # returns both provider and source as "wikimedia".
    if value.get("provider") != "wikimedia" or value.get("source") != "wikimedia":
        return None

    media_url = _https_url(value.get("url"), ALLOWED_MEDIA_HOSTS)
    landing_url = _https_url(value.get("foreign_landing_url"), ALLOWED_LANDING_HOSTS)
    if not media_url or not landing_url:
        return None

    filetype = value.get("filetype")
    if not isinstance(filetype, str):
        filetype = urlsplit(media_url).path.rsplit(".", 1)[-1]
    if filetype.lower() != "mp3" or not urlsplit(media_url).path.lower().endswith(".mp3"):
        return None

    title = value.get("title")
    identifier = value.get("id")
    if not isinstance(title, str) or not title.strip():
        return None
    if not isinstance(identifier, str) or not identifier.strip():
        return None

    expected_license_paths = {
        "cc0": "/publicdomain/zero/1.0/",
        "pdm": "/publicdomain/mark/1.0/",
    }
    license_url = _https_url(value.get("license_url"), {"creativecommons.org"})
    if license_url is None or not urlsplit(license_url).path.startswith(
        expected_license_paths[license_code.lower()]
    ):
        return None

    creator = value.get("creator")
    creator = creator.strip() if isinstance(creator, str) and creator.strip() else None
    creator_url = _https_url(value.get("creator_url"), ALLOWED_CREATOR_HOSTS)

    duration = value.get("duration")
    duration_ms = (
        duration
        if isinstance(duration, int) and not isinstance(duration, bool) and duration > 0
        else None
    )
    filesize = value.get("filesize")
    size_bytes = (
        filesize
        if isinstance(filesize, int) and not isinstance(filesize, bool) and filesize > 0
        else None
    )
    attribution = value.get("attribution")
    attribution = (
        attribution.strip() if isinstance(attribution, str) and attribution.strip() else None
    )

    return {
        "id": identifier,
        "title": title.strip(),
        "creator": creator,
        "creator_url": creator_url,
        "duration_ms": duration_ms,
        "size_bytes": size_bytes,
        "format": "mp3",
        "provider": "openverse",
        "source": "wikimedia",
        "download_url": media_url,
        "source_page_url": landing_url,
        "license": license_code.lower(),
        "license_url": license_url,
        "attribution": attribution,
        "rights_status": "catalog_claim_not_independently_verified",
    }


class OpenverseAudioProvider:
    """Search openly licensed Wikimedia Commons audio without YouTube extraction."""

    def __init__(
        self,
        *,
        timeout_seconds: int = 12,
        api_token: str | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._owns_http_client = http_client is None
        headers = {"Accept": "application/json", "User-Agent": "TuneFetcher/1.0"}
        if api_token:
            headers["Authorization"] = f"Bearer {api_token}"
        self._http = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            headers=headers,
        )

    async def aclose(self) -> None:
        if self._owns_http_client:
            await self._http.aclose()

    async def search(self, query: str, limit: int = 10) -> dict[str, Any]:
        try:
            response = await self._http.get(
                OPENVERSE_API_URL,
                params={
                    "q": query,
                    "page": 1,
                    "page_size": min(max(limit, 1), 20),
                    "source": "wikimedia_audio",
                    "license": "cc0,pdm",
                    "extension": "mp3",
                    "filter_dead": "true",
                    "mature": "false",
                    "category": "music",
                },
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("openverse_audio_search_unavailable: %s", type(exc).__name__)
            raise AudioProviderUnavailable("The open audio catalogue is unavailable.") from exc

        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise AudioProviderProtocolError("Openverse returned an invalid audio search response.")

        results = []
        seen: set[str] = set()
        for raw in payload["results"]:
            candidate = _normalize_result(raw)
            if candidate is None or candidate["id"] in seen:
                continue
            results.append(candidate)
            seen.add(candidate["id"])
            if len(results) >= limit:
                break

        total = payload.get("result_count")
        if not isinstance(total, int) or total < 0:
            total = len(results)

        return {"query": query, "total": total, "results": results}
