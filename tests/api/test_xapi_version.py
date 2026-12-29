"""Tests for X-Experience-API-Version on LRS routes."""

import pytest


@pytest.mark.anyio
async def test_xapi_version_header_is_returned_without_request_header(client):
    """Missing X-Experience-API-Version is allowed; the LRS still returns 1.0.3."""
    response = await client.get("/xAPI/statements/")
    assert response.status_code == 401
    assert response.headers["x-experience-api-version"] == "1.0.3"


@pytest.mark.anyio
@pytest.mark.parametrize("version", ["1.0.0", "1.0.1", "1.0.2", "1.0.3"])
async def test_xapi_supported_version_header_is_accepted(client, version):
    """1.0.x versions are accepted and echoed as 1.0.3."""
    response = await client.get(
        "/xAPI/statements/",
        headers={"X-Experience-API-Version": version},
    )
    assert response.status_code == 401
    assert response.headers["x-experience-api-version"] == "1.0.3"


@pytest.mark.anyio
@pytest.mark.parametrize("version", ["2.0.0", "1.0.4", "0.95", "foo"])
async def test_xapi_unknown_version_header_returns_400(client, version):
    """A present unknown version is a 400, not a silent ignore."""
    response = await client.get(
        "/xAPI/statements/",
        headers={"X-Experience-API-Version": version},
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "Unsupported X-Experience-API-Version"}
    assert response.headers["x-experience-api-version"] == "1.0.3"


@pytest.mark.anyio
async def test_health_ignores_unknown_xapi_version(client):
    """Probes are not xAPI resources: unknown version must not 400 them."""
    response = await client.get(
        "/__lbheartbeat__",
        headers={"X-Experience-API-Version": "2.0.0"},
    )
    assert response.status_code == 200
    assert "x-experience-api-version" not in response.headers
