"""Tests for the api.auth.oidc module."""

import json

import jwt as pyjwt
import pytest
import responses
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from pydantic import TypeAdapter

from ralph.api.auth.oidc import (
    TokenIntrospection,
    UserInfo,
    discover_provider,
    get_oidc_user,
    get_public_keys,
    get_token_introspection,
    get_user_info,
    get_user_info_data,
)
from ralph.conf import AuthBackend
from ralph.models.xapi.base.agents import BaseXapiAgentWithOpenId

from tests.fixtures.auth import (
    AUDIENCE,
    ISSUER_URI,
    OTHER_CLIENT_ID,
    PUBLIC_KEY_ID,
    TOKEN_ISS,
    encode_jwt,
    get_jwk,
    mock_oidc_user,
)
from tests.fixtures.backends import get_es_test_backend
from tests.helpers import (
    assert_statement_get_responses_are_equivalent,
    configure_env_for_mock_oidc_auth,
    mock_statement,
)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "response_content_type,is_valid,token_data",
    [
        ("application/json", True, {"sub": "my_user_2", "scope": "statements/write"}),
        ("application/jwt", True, {"sub": "my_user_1", "scope": "statements/write"}),
    ],
)
@responses.activate
async def test_api_auth_oidc_userinfo(  # noqa: PLR0913
    mock_discovery_response,
    mock_oidc_jwks,
    monkeypatch,
    response_content_type,
    is_valid,
    token_data,
):

    monkeypatch.setattr(
        "ralph.api.auth.oidc.settings.RUNSERVER_AUTH_OIDC_ISSUER_URI",
        ISSUER_URI,
    )
    monkeypatch.setattr(
        "ralph.api.auth.oidc.settings.RUNSERVER_AUTH_OIDC_AUDIENCE",
        AUDIENCE,
    )
    user_info = UserInfo(**token_data)
    auth_header = "Bearer a_token"

    # Cache clear
    get_user_info_data.cache_clear()

    response_body = token_data
    if response_content_type == "application/json":
        response_body = json.dumps(token_data)
    elif response_content_type == "application/jwt":
        responses.add(
            responses.GET,
            mock_discovery_response["jwks_uri"],
            json=mock_oidc_jwks,
            status=200,
            headers={"Content-Type": "application/json"},
        )
        response_body = encode_jwt(
            algorithm="RS256",
            claims={
                **token_data,
                "iss": ISSUER_URI,
                "aud": AUDIENCE,
                "iat": 0,
                "exp": 9999999999,
            },
            headers={"kid": PUBLIC_KEY_ID},
        )
    responses.add(
        responses.GET,
        mock_discovery_response["userinfo_endpoint"],
        body=response_body,
        status=200,
        headers={"Content-Type": response_content_type},
    )

    if is_valid:
        res_user_info = get_user_info(mock_discovery_response, auth_header=auth_header)

        assert res_user_info == user_info
    else:
        with pytest.raises(HTTPException) as exc_info:
            get_user_info(mock_discovery_response, auth_header=auth_header)
        assert exc_info.value.status_code == 400
        assert "text/html" in exc_info.value.detail


@pytest.mark.anyio
@pytest.mark.parametrize(
    "active,access_token,token_data",
    [
        (
            True,
            "a_token",
            {
                "iss": TOKEN_ISS,
                "client_id": "client_1",
                "sub": "my_user_1",
                "scope": "statements/write",
                "exp": 9999999999,
                "iat": 0,
            },
        ),
        (
            True,
            "another_token",
            {
                "iss": TOKEN_ISS,
                "client_id": "client_2",
                "scope": "statements/write",
                "exp": 9999999999,
                "iat": 0,
            },
        ),
        (
            False,
            "an_invalid_token",
            {
                "iss": TOKEN_ISS,
                "client_id": "client_1",
                "sub": "my_user_2",
                "scope": "statements/write",
                "exp": 9999999999,
                "iat": 0,
            },
        ),
    ],
)
@responses.activate
async def test_api_auth_oidc_introspection(
    mock_discovery_response, active, access_token, token_data
):

    client_basic_auth_header = "Basic aaaaa"

    # Cache clear
    get_user_info_data.cache_clear()

    response_body = {**token_data, "active": active}

    responses.add(
        responses.POST,
        mock_discovery_response["introspection_endpoint"],
        json=response_body,
        status=200,
        headers={"Content-Type": "application/json"},
    )
    if active:
        token_info = TokenIntrospection(**token_data)
        res_token_info = get_token_introspection(
            mock_discovery_response["introspection_endpoint"],
            token=access_token,
            client_basic_auth_header=client_basic_auth_header,
        )
        assert res_token_info == token_info
    else:
        with pytest.raises(HTTPException) as exc_info:
            get_token_introspection(
                mock_discovery_response["introspection_endpoint"],
                token=access_token,
                client_basic_auth_header=client_basic_auth_header,
            )
        assert exc_info.value.status_code == 401


@pytest.mark.anyio
@responses.activate
@pytest.mark.parametrize(
    "runserver_auth_backends,sub,enable_oidc_client,userinfo_response_type",
    [
        ([AuthBackend.BASIC, AuthBackend.OIDC], "user_1", True, "jwt"),
        ([AuthBackend.OIDC], "user_2", True, "plain"),
        ([AuthBackend.OIDC], "user_3", True, "jwt"),
        ([AuthBackend.OIDC], None, True, "jwt"),
        ([AuthBackend.OIDC], "user_4", False, None),
    ],
)
async def test_api_auth_oidc_get_whoami_valid(  # noqa: PLR0913
    client,
    monkeypatch,
    runserver_auth_backends,
    sub,
    enable_oidc_client,
    userinfo_response_type,
):
    """Test a valid OpenId Connect authentication."""

    configure_env_for_mock_oidc_auth(
        monkeypatch, runserver_auth_backends, enable_oidc_client=enable_oidc_client
    )

    oidc_token = mock_oidc_user(
        sub=sub,
        scopes=["all", "profile/read"],
        userinfo_response_type=userinfo_response_type,
    )

    headers = {"Authorization": f"Bearer {oidc_token}"}
    response = await client.get(
        "/whoami",
        headers=headers,
    )
    assert response.status_code == 200
    assert len(response.json().keys()) == 2
    iss = ISSUER_URI if not enable_oidc_client else TOKEN_ISS
    agent = {
        "openid": (
            f"{iss}/application/{OTHER_CLIENT_ID}" if sub is None else f"{iss}/{sub}"
        ),
        "objectType": "Agent",
    }

    assert response.json()["agent"] == agent
    assert TypeAdapter(BaseXapiAgentWithOpenId).validate_python(
        response.json()["agent"]
    )
    assert sorted(response.json()["scopes"]) == ["all", "profile/read"]
    assert "target" not in response.json()


@pytest.mark.anyio
@responses.activate
async def test_api_auth_oidc_rejects_unexpected_audience(client, monkeypatch):
    """Introspection accepts the token only when its audience matches."""
    configure_env_for_mock_oidc_auth(monkeypatch)
    monkeypatch.setattr(
        "ralph.api.auth.oidc.settings.RUNSERVER_AUTH_OIDC_AUDIENCE",
        "http://not-this-lrs",
    )
    oidc_token = mock_oidc_user(scopes=["all", "profile/read"])
    response = await client.get(
        "/whoami",
        headers={"Authorization": f"Bearer {oidc_token}"},
    )
    assert response.status_code == 401


@pytest.mark.anyio
@pytest.mark.parametrize(
    "runserver_auth_backends,userinfo_response_type",
    [
        ([AuthBackend.BASIC, AuthBackend.OIDC], "jwt"),
        ([AuthBackend.OIDC], "plain"),
        ([AuthBackend.OIDC], "jwt"),
    ],
)
@responses.activate
async def test_api_auth_oidc_post_statements_to_target(
    client, monkeypatch, runserver_auth_backends, es_custom, userinfo_response_type
):
    """Test a valid OpenId Connect authentication."""

    configure_env_for_mock_oidc_auth(monkeypatch, runserver_auth_backends)

    # Create user pointing to a custom target
    target = "custom_target"
    oidc_token = mock_oidc_user(
        scopes=["all", "profile/read"],
        target=target,
        userinfo_response_type=userinfo_response_type,
    )

    monkeypatch.setattr(
        "ralph.api.routers.statements.BACKEND_CLIENT", get_es_test_backend()
    )
    statement = mock_statement()

    # Create both default and custom indexes
    es_custom()
    es_client = es_custom(index=target)

    response = await client.post(
        "/xAPI/statements/",
        headers={"Authorization": f"Bearer {oidc_token}"},
        json=statement,
    )
    assert response.status_code == 200

    es_client.indices.refresh(index=target)

    response = await client.get(
        "/xAPI/statements/",
        headers={"Authorization": f"Bearer {oidc_token}"},
    )
    assert response.status_code == 200
    assert_statement_get_responses_are_equivalent(
        response.json(), {"statements": [statement]}
    )

    # Check that a user with default target cannot see these statements
    oidc_token = mock_oidc_user(scopes=["all", "profile/read"])

    response = await client.get(
        "/xAPI/statements/",
        headers={"Authorization": f"Bearer {oidc_token}"},
    )
    assert response.status_code == 500


@pytest.mark.anyio
@pytest.mark.parametrize(
    "userinfo_response_type",
    ["jwt", "plain"],
)
@responses.activate
async def test_api_auth_oidc_get_whoami_invalid_token(
    client, monkeypatch, userinfo_response_type
):
    """Test API with an invalid audience."""

    configure_env_for_mock_oidc_auth(monkeypatch)

    mock_oidc_user(userinfo_response_type=userinfo_response_type)

    response = await client.get(
        "/whoami",
        headers={"Authorization": "Bearer wrong_token"},
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json() == {"detail": "Could not validate credentials"}


@pytest.mark.anyio
@responses.activate
async def test_api_auth_oidc_get_whoami_invalid_discovery(
    client, monkeypatch, access_token
):
    """Test API with an invalid provider discovery."""

    configure_env_for_mock_oidc_auth(monkeypatch)

    # Clear LRU cache
    discover_provider.cache_clear()
    get_public_keys.cache_clear()
    get_token_introspection.cache_clear()
    get_user_info_data.cache_clear()

    # Mock request to get provider configuration
    responses.add(
        responses.GET,
        f"{ISSUER_URI}/.well-known/openid-configuration",
        json=None,
        status=500,
    )

    response = await client.get(
        "/whoami",
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Identity provider unavailable"}


@pytest.mark.anyio
@responses.activate
async def test_api_auth_oidc_get_whoami_invalid_keys(
    client, monkeypatch, mock_discovery_response, mock_oidc_jwks, access_token
):
    """Test API with an invalid request for keys."""

    configure_env_for_mock_oidc_auth(monkeypatch)

    # Clear LRU cache
    discover_provider.cache_clear()
    get_public_keys.cache_clear()

    # Mock request to get provider configuration
    responses.add(
        responses.GET,
        f"{ISSUER_URI}/.well-known/openid-configuration",
        json=mock_discovery_response,
        status=200,
    )

    # Mock request to get keys
    responses.add(
        responses.GET,
        mock_discovery_response["jwks_uri"],
        json=mock_oidc_jwks,
        status=500,
    )

    response = await client.get(
        "/whoami",
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Identity provider unavailable"}


@pytest.mark.anyio
@responses.activate
async def test_api_auth_oidc_get_whoami_invalid_header(client, monkeypatch):
    """Test API with an invalid request header."""

    configure_env_for_mock_oidc_auth(monkeypatch)

    oidc_token = mock_oidc_user()

    response = await client.get(
        "/whoami",
        headers={"Authorization": f"Wrong header {oidc_token}"},
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json() == {"detail": "Invalid authentication credentials"}


@pytest.mark.anyio
@responses.activate
async def test_api_auth_oidc_get_whoami_invalid_backend(client, fs, monkeypatch):
    """Check for an exception when providing valid OIDC credentials while
    OIDC authentication is not supported.
    """

    configure_env_for_mock_oidc_auth(monkeypatch, [AuthBackend.BASIC])

    oidc_token = mock_oidc_user(scopes=["all", "profile/read"])

    headers = {"Authorization": f"Bearer {oidc_token}"}
    response = await client.get(
        "/whoami",
        headers=headers,
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid authentication credentials"}


@pytest.mark.anyio
@responses.activate
async def test_api_auth_oidc_disabled_does_not_call_idp(client, monkeypatch):
    """With only Basic enabled, a Bearer token must not contact the IdP."""
    configure_env_for_mock_oidc_auth(monkeypatch, [AuthBackend.BASIC])
    discover_provider.cache_clear()
    get_public_keys.cache_clear()
    get_token_introspection.cache_clear()
    get_user_info_data.cache_clear()
    responses.add(
        responses.GET,
        f"{ISSUER_URI}/.well-known/openid-configuration",
        json=None,
        status=500,
    )
    response = await client.get(
        "/whoami",
        headers={"Authorization": "Bearer ignored.token"},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid authentication credentials"}
    assert len(responses.calls) == 0


def _offline_jwt(drop=(), **overrides):
    """Return an RS256 JWT for the offline (no IdP client) OIDC path."""
    claims = {
        "sub": "user_jwt",
        "scope": "all",
        "iss": ISSUER_URI,
        "aud": AUDIENCE,
        "iat": 0,
        "exp": 9999999999,
    }
    claims.update(overrides)
    for key in drop:
        claims.pop(key, None)
    return encode_jwt(
        claims=claims,
        algorithm="RS256",
        headers={"kid": PUBLIC_KEY_ID},
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "token",
    [
        _offline_jwt(iss="https://evil.example"),
        _offline_jwt(drop=("aud",)),
        pyjwt.encode(
            {
                "sub": "user_jwt",
                "scope": "all",
                "iss": ISSUER_URI,
                "aud": AUDIENCE,
                "iat": 0,
                "exp": 9999999999,
            },
            "not-the-idp-key",
            algorithm="HS256",
        ),
        _offline_jwt(exp=1),
    ],
)
@responses.activate
async def test_api_auth_oidc_rejects_untrusted_jwt_claims(client, monkeypatch, token):
    """Bad issuer, missing audience, HS256, or expired JWT must be 401 not 500."""
    configure_env_for_mock_oidc_auth(monkeypatch, enable_oidc_client=False)
    monkeypatch.setattr(
        "ralph.api.auth.oidc.settings.RUNSERVER_AUTH_OIDC_CLIENT_ID",
        None,
    )
    monkeypatch.setattr(
        "ralph.api.auth.oidc.settings.RUNSERVER_AUTH_OIDC_CLIENT_SECRET",
        None,
    )
    mock_oidc_user(userinfo_response_type=None)
    response = await client.get(
        "/whoami",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Could not validate credentials"}


@pytest.mark.anyio
@responses.activate
async def test_api_auth_oidc_refetches_jwks_on_unknown_kid(
    client, monkeypatch, mock_discovery_response
):
    """A rotated signing key must be fetched even if JWKS were already cached."""
    configure_env_for_mock_oidc_auth(monkeypatch, enable_oidc_client=False)
    monkeypatch.setattr(
        "ralph.api.auth.oidc.settings.RUNSERVER_AUTH_OIDC_CLIENT_ID",
        None,
    )
    monkeypatch.setattr(
        "ralph.api.auth.oidc.settings.RUNSERVER_AUTH_OIDC_CLIENT_SECRET",
        None,
    )
    discover_provider.cache_clear()
    get_public_keys.cache_clear()

    from tests.fixtures import public_key as fixture_public_key

    jwks_uri = mock_discovery_response["jwks_uri"]
    responses.add(
        responses.GET,
        f"{ISSUER_URI}/.well-known/openid-configuration",
        json=mock_discovery_response,
        status=200,
    )
    responses.add(
        responses.GET,
        jwks_uri,
        json={"keys": [get_jwk(fixture_public_key)]},
        status=200,
    )
    token_a = encode_jwt(
        claims={
            "sub": "user_jwt",
            "scope": "all",
            "iss": ISSUER_URI,
            "aud": AUDIENCE,
            "iat": 0,
            "exp": 9999999999,
        },
        algorithm="RS256",
        headers={"kid": PUBLIC_KEY_ID},
    )
    first = await client.get("/whoami", headers={"Authorization": f"Bearer {token_a}"})
    assert first.status_code == 200

    rotated = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    rotated_kid = "rotated-key-id"
    rotated_jwk = get_jwk(rotated.public_key())
    rotated_jwk["kid"] = rotated_kid
    responses.replace(
        responses.GET,
        jwks_uri,
        json={"keys": [rotated_jwk]},
        status=200,
    )
    token_b = pyjwt.encode(
        {
            "sub": "user_jwt",
            "scope": "all",
            "iss": ISSUER_URI,
            "aud": AUDIENCE,
            "iat": 0,
            "exp": 9999999999,
        },
        rotated.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
        algorithm="RS256",
        headers={"kid": rotated_kid},
    )
    second = await client.get("/whoami", headers={"Authorization": f"Bearer {token_b}"})
    assert second.status_code == 200


@responses.activate
def test_api_auth_oidc_introspection_rejects_cached_expired_token(
    mock_discovery_response, monkeypatch
):
    """A cached introspection result must not outlive the token exp claim."""
    get_token_introspection.cache_clear()
    times = iter([1_000.0, 5_000.0])
    monkeypatch.setattr("ralph.api.auth.oidc._utcnow_ts", lambda: next(times))
    responses.add(
        responses.POST,
        mock_discovery_response["introspection_endpoint"],
        json={
            "active": True,
            "iss": TOKEN_ISS,
            "client_id": "client_1",
            "sub": "my_user_1",
            "scope": "statements/write",
            "exp": 2_000.0,
            "iat": 0.0,
        },
        status=200,
    )
    first = get_token_introspection(
        mock_discovery_response["introspection_endpoint"],
        token="cached_token",
        client_basic_auth_header="Basic aaaaa",
    )
    assert first.sub == "my_user_1"
    with pytest.raises(HTTPException) as exc_info:
        get_token_introspection(
            mock_discovery_response["introspection_endpoint"],
            token="cached_token",
            client_basic_auth_header="Basic aaaaa",
        )
    assert exc_info.value.status_code == 401


def test_api_auth_oidc_get_oidc_user_is_async():
    """OIDC auth must be async so IdP HTTP does not block the event loop (M12)."""
    import inspect

    assert inspect.iscoroutinefunction(get_oidc_user)


@pytest.mark.anyio
@responses.activate
async def test_api_auth_oidc_idp_http_runs_off_event_loop(monkeypatch):
    """IdP ``requests`` calls must not run on the asyncio event-loop thread."""
    import threading

    import requests

    configure_env_for_mock_oidc_auth(monkeypatch)
    token = mock_oidc_user(scopes=["all"])
    loop_ident = threading.get_ident()
    http_idents = []

    def _spy(orig):
        def wrapped(*args, **kwargs):
            http_idents.append(threading.get_ident())
            return orig(*args, **kwargs)

        return wrapped

    monkeypatch.setattr("ralph.api.auth.oidc.requests.get", _spy(requests.get))
    monkeypatch.setattr("ralph.api.auth.oidc.requests.post", _spy(requests.post))

    user = await get_oidc_user(f"Bearer {token}")
    assert user is not None
    assert str(user.agent.openid).endswith("/123|oidc")
    assert http_idents
    assert loop_ident not in http_idents
