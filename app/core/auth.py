import secrets
from typing import Annotated

from fastapi import Header, HTTPException, Request, status

from app.core.config import Settings


async def require_service_token(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    settings: Settings = request.app.state.settings
    configured = settings.syncinit_service_token
    expected = configured.get_secret_value() if configured else ""

    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "service_auth_not_configured",
                "message": "Service authentication is not configured.",
            },
        )

    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"WWW-Authenticate": "Bearer"},
            detail={
                "code": "authentication_required",
                "message": "A service bearer token is required.",
            },
        )

    scheme, separator, supplied = authorization.partition(" ")
    valid = bool(separator and scheme.lower() == "bearer" and supplied)
    if valid:
        valid = secrets.compare_digest(supplied, expected)

    if not valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"WWW-Authenticate": "Bearer"},
            detail={
                "code": "invalid_service_token",
                "message": "The service bearer token is invalid.",
            },
        )
