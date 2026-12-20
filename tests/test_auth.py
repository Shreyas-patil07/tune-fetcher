from fastapi import Depends

from app.core.auth import require_service_token


def test_service_token_accepts_valid_bearer_token(client, application):
    @application.get("/_test/protected", dependencies=[Depends(require_service_token)])
    async def protected_route():
        return {"status": "authorized"}

    response = client.get(
        "/_test/protected",
        headers={"Authorization": "Bearer test-service-token-for-local-tests"},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "authorized"}


def test_service_token_rejects_missing_token(client, application):
    @application.get("/_test/missing-token", dependencies=[Depends(require_service_token)])
    async def protected_route():
        return {"status": "authorized"}

    response = client.get("/_test/missing-token")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


def test_service_token_rejects_invalid_token(client, application):
    @application.get("/_test/invalid-token", dependencies=[Depends(require_service_token)])
    async def protected_route():
        return {"status": "authorized"}

    response = client.get(
        "/_test/invalid-token",
        headers={"Authorization": "Bearer wrong-token"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_service_token"


def test_service_token_rejects_wrong_auth_scheme(client, application):
    @application.get("/_test/wrong-scheme", dependencies=[Depends(require_service_token)])
    async def protected_route():
        return {"status": "authorized"}

    response = client.get(
        "/_test/wrong-scheme",
        headers={"Authorization": "Basic test-service-token-for-local-tests"},
    )

    assert response.status_code == 401
