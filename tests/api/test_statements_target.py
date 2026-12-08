"""Reject unsafe LRS targets on GET/POST/PUT."""

import pytest

from ralph.api.auth.basic import get_basic_auth_user

from tests.fixtures.auth import mock_basic_auth_user
from tests.helpers import mock_statement


@pytest.mark.anyio
@pytest.mark.parametrize("target", ["../x", "a,b", "x; DROP", "BadIndex", ""])
async def test_api_statements_reject_unsafe_target(client, fs, target):
    """User-controlled targets must match ^[a-z0-9_-]{1,64}$ or the API returns 400."""
    credentials = mock_basic_auth_user(fs, scopes=["all"], target=target)
    get_basic_auth_user.cache_clear()
    headers = {"Authorization": f"Basic {credentials}"}
    statement = mock_statement()

    get_response = await client.get("/xAPI/statements/", headers=headers)
    assert get_response.status_code == 400

    post_response = await client.post(
        "/xAPI/statements/", headers=headers, json=statement
    )
    assert post_response.status_code == 400

    put_response = await client.put(
        f"/xAPI/statements/?statementId={statement['id']}",
        headers=headers,
        json=statement,
    )
    assert put_response.status_code == 400
