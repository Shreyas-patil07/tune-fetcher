from fastapi import Query


def test_validation_errors_use_standard_error_envelope(client, application):
    @application.get("/_test/validation")
    async def validation_route(limit: int = Query(ge=1, le=10)):
        return {"limit": limit}

    response = client.get("/_test/validation?limit=100")

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["code"] == "invalid_request"
    assert payload["error"]["request_id"]
    assert "detail" not in payload
