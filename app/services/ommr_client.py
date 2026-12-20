from typing import Any

import httpx


class OMMRError(Exception):
    """Base exception for OMMR integration failures."""


class OMMRNotConfigured(OMMRError):
    """Raised when no OMMR base URL has been configured."""


class OMMRUnavailable(OMMRError):
    """Raised when OMMR cannot complete a request."""


class OMMRProtocolError(OMMRError):
    """Raised when OMMR returns an unexpected payload."""


class OMMRClient:
    def __init__(
        self,
        base_url: str | None,
        timeout_seconds: int = 12,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/") if base_url else None
        self._timeout = httpx.Timeout(timeout_seconds)
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

        if self._base_url:
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout,
                transport=transport,
                headers={"accept": "application/json"},
            )

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        if not self._base_url:
            raise OMMRNotConfigured("OMMR_BASE_URL is not configured.")
        if self._client is None:
            raise OMMRNotConfigured("OMMR client is closed.")

        try:
            response = await self._client.get(path, params=params)
        except httpx.TimeoutException as exc:
            raise OMMRUnavailable("OMMR request timed out.") from exc
        except httpx.RequestError as exc:
            raise OMMRUnavailable("OMMR could not be reached.") from exc

        if response.status_code == 429 or response.status_code >= 500:
            raise OMMRUnavailable(f"OMMR returned HTTP {response.status_code}.")
        if response.status_code >= 400:
            raise OMMRUnavailable(f"OMMR rejected the request with HTTP {response.status_code}.")

        try:
            payload = response.json()
        except ValueError as exc:
            raise OMMRProtocolError("OMMR returned invalid JSON.") from exc

        if not isinstance(payload, dict):
            raise OMMRProtocolError("OMMR returned an unexpected response shape.")
        return payload

    async def search(
        self,
        query: str,
        sources: str,
        page: int,
        limit: int,
    ) -> dict[str, Any]:
        return await self._get(
            "/v1/search",
            {
                "q": query,
                "sources": sources,
                "page": page,
                "limit": limit,
            },
        )

    async def resolve(
        self,
        artist: str,
        title: str,
        album: str | None,
        sources: str,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "artist": artist,
            "title": title,
            "sources": sources,
        }
        if album:
            params["album"] = album
        return await self._get("/v1/resolve", params)
