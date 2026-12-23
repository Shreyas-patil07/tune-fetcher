import asyncio
import logging
import re
from typing import Any
from urllib.parse import parse_qsl, urlsplit, urlunsplit

import httpx

from app.services.audio_providers.openverse import (
    AudioProviderProtocolError,
    AudioProviderUnavailable,
)

logger = logging.getLogger(__name__)
API_URL = "https://api.jamendo.com/v3.0/tracks/"
LICENSE_PATH = re.compile(
    r"/licenses/(by|by-sa|by-nd|by-nc|by-nc-sa|by-nc-nd)/(?:[1-4]\.0|2\.5)/?$"
)


class _JamendoCredentialFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not ("api.jamendo.com" in message and "client_id=" in message)


# HTTPX logs full request URLs at INFO, including query credentials.
logging.getLogger("httpx").addFilter(_JamendoCredentialFilter())


def _url(value: Any, *, license_url: bool = False) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        if parsed.username or parsed.password or parsed.port not in (None, 443):
            return None
    except ValueError:
        return None
    if parsed.fragment:
        return None
    if license_url:
        if host != "creativecommons.org" or not LICENSE_PATH.fullmatch(parsed.path):
            return None
        if parsed.scheme not in {"http", "https"} or parsed.query:
            return None
        return urlunsplit(("https", host, parsed.path, "", ""))
    if parsed.scheme != "https" or not host.endswith(".storage.jamendo.com"):
        return None
    if any(key.lower() == "client_id" for key, _ in parse_qsl(parsed.query)):
        return None
    return value


def _normalize(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    identifier, title, artist = (raw.get(key) for key in ("id", "name", "artist_name"))
    if not isinstance(identifier, str) or not identifier.isascii() or not identifier.isdigit():
        return None
    if not all(isinstance(x, str) and x.strip() for x in (title, artist)):
        return None
    stream = _url(raw.get("audio"))
    license_url = _url(raw.get("license_ccurl"), license_url=True)
    if not stream or not license_url:
        return None
    duration = raw.get("duration")
    download_allowed = raw.get("audiodownload_allowed") is True
    download_url = _url(raw.get("audiodownload")) if download_allowed else None
    return {
        "id": identifier,
        "title": title.strip(),
        "creator": artist.strip(),
        "duration_ms": duration * 1000
        if isinstance(duration, int) and not isinstance(duration, bool) and duration > 0
        else None,
        "provider": "jamendo",
        "format": "mp3",
        "stream_url": stream,
        "source_page_url": f"https://www.jamendo.com/track/{identifier}",
        "license": urlsplit(license_url).path.split("/")[2],
        "license_url": license_url,
        "download_allowed": download_allowed,
        "download_url": download_url,
        "rights_status": "catalog_claim_not_independently_verified",
    }


class JamendoAudioProvider:
    def __init__(
        self,
        client_id: str,
        *,
        timeout_seconds: int = 12,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._client_id = client_id
        self._owns_http_client = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout_seconds)

    async def aclose(self) -> None:
        if self._owns_http_client:
            await self._http.aclose()

    async def search(self, query: str, limit: int = 10) -> dict[str, Any]:
        limit = min(max(limit, 1), 20)
        try:
            response = await self._http.get(
                API_URL,
                params={
                    "client_id": self._client_id,
                    "format": "json",
                    "namesearch": query,
                    "limit": limit,
                    "type": "single albumtrack",
                    "audioformat": "mp32",
                    "audiodlformat": "mp32",
                },
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning("jamendo_http_error: %s", type(exc).__name__)
            raise AudioProviderUnavailable("Jamendo is unavailable.") from None
        try:
            payload = response.json()
        except ValueError:
            raise AudioProviderProtocolError("Invalid Jamendo response.") from None
        if not isinstance(payload, dict) or not isinstance(payload.get("headers"), dict):
            raise AudioProviderProtocolError("Invalid Jamendo response.")
        if payload["headers"].get("status") != "success":
            logger.warning("jamendo_api_rejected_request")
            raise AudioProviderUnavailable("Jamendo rejected the request.")
        if not isinstance(payload.get("results"), list):
            raise AudioProviderProtocolError("Invalid Jamendo results.")
        results = []
        seen = set()
        for raw in payload["results"]:
            item = _normalize(raw)
            if item and item["id"] not in seen:
                results.append(item)
                seen.add(item["id"])
                if len(results) >= limit:
                    break
        return {"results": results, "total": len(results)}

    async def smoke_test(self) -> None:
        """Opt-in diagnostic; verify one permitted download without persisting bytes."""
        download_tested = False
        for query in ("Alfaaz", "Love"):
            try:
                payload = await self.search(query)
                items = payload["results"]
                stream_status = None
                stream_type = None
                if items:
                    try:
                        response = await self._http.head(
                            items[0]["stream_url"], follow_redirects=True
                        )
                        stream_status = response.status_code
                        stream_type = response.headers.get("content-type", "").split(";")[0]
                        if stream_type not in {
                            "audio/mpeg",
                            "audio/mp3",
                            "application/octet-stream",
                        }:
                            stream_type = "other"
                    except httpx.HTTPError:
                        pass
                logging.getLogger("uvicorn.error").info(
                    "jamendo_smoke query=%s count=%d download_allowed=%d stream_head=%s type=%s",
                    query,
                    len(items),
                    sum(item["download_allowed"] for item in items),
                    stream_status,
                    stream_type,
                )
                if not download_tested:
                    downloadable = next((item for item in items if item["download_url"]), None)
                    if downloadable:
                        download_tested = True
                        await self._download_smoke(downloadable["download_url"])
            except (AudioProviderUnavailable, AudioProviderProtocolError) as exc:
                logging.getLogger("uvicorn.error").warning(
                    "jamendo_smoke query=%s failed=%s", query, type(exc).__name__
                )

    async def _download_smoke(self, url: str) -> None:
        log = logging.getLogger("uvicorn.error")
        size = 0
        maximum = 25 * 1024 * 1024
        try:
            async with asyncio.timeout(35):
                async with self._http.stream(
                    "GET", url, follow_redirects=True, headers={"Accept-Encoding": "identity"}
                ) as response:
                    response.raise_for_status()
                    media_type = response.headers.get("content-type", "").split(";")[0]
                    if not re.fullmatch(r"[a-zA-Z0-9.+_-]+/[a-zA-Z0-9.+_-]+", media_type):
                        media_type = "unknown"
                    async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
                        if size == 0 and not (
                            chunk.startswith(b"ID3")
                            or (len(chunk) >= 2 and chunk[0] == 0xFF and chunk[1] & 0xE0 == 0xE0)
                        ):
                            log.warning("jamendo_download_smoke failed=not_mp3 type=%s", media_type)
                            return
                        size += len(chunk)
                        if size > maximum:
                            log.warning("jamendo_download_smoke failed=size_limit")
                            return
                    declared = response.headers.get("content-length")
                    complete = size > 0 and (
                        declared is None or (declared.isdigit() and int(declared) == size)
                    )
                    log.info(
                        "jamendo_download_smoke status=%d bytes=%d type=%s complete=%s",
                        response.status_code,
                        size,
                        media_type,
                        complete,
                    )
        except (httpx.HTTPError, TimeoutError) as exc:
            log.warning("jamendo_download_smoke failed=%s", type(exc).__name__)
