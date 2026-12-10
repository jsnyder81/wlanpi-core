from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from wlanpi_core.asgi import app
from wlanpi_core.core.token import AUTH_CLOCK_NOT_SET, TokenValidationResult

WHOAMI_PATH = "/api/v1/auth/whoami"


@pytest.fixture
def endpoint_state(monkeypatch):
    token_manager = SimpleNamespace(verify_token=AsyncMock())
    monkeypatch.setattr(app.state, "token_manager", token_manager, raising=False)
    return token_manager


def _client():
    return TestClient(app, client=("127.0.0.1", 50000))


def test_whoami_returns_token_metadata_for_valid_bearer(endpoint_state):
    iat = int(datetime(2026, 12, 10, 15, 0, 0, tzinfo=UTC).timestamp())
    exp = int(datetime(2026, 12, 17, 15, 0, 0, tzinfo=UTC).timestamp())
    endpoint_state.verify_token.return_value = TokenValidationResult(
        is_valid=True,
        token="valid-jwt",
        payload={
            "sub": "wlanpi-abc",
            "iss": "wlanpi-core",
            "did": "mcp-client",
            "kid": "3",
            "jti": "9f86d081884c7d659a2feaa0c55ad015",
            "iat": iat,
            "exp": exp,
            "bid": "boot-id-should-not-leak",
            "bexp": 999999.0,
        },
        device_id="mcp-client",
        key_id=3,
    )

    resp = _client().get(WHOAMI_PATH, headers={"Authorization": "Bearer valid-jwt"})

    assert resp.status_code == 200
    assert resp.json() == {
        "device_id": "mcp-client",
        "token_id": "9f86d081884c7d659a2feaa0c55ad015",
        "subject": "wlanpi-abc",
        "issuer": "wlanpi-core",
        "key_id": 3,
        "issued_at": "2026-12-10T15:00:00Z",
        "expires_at": "2026-12-17T15:00:00Z",
    }
    endpoint_state.verify_token.assert_awaited_once_with("valid-jwt")


def test_whoami_returns_401_when_authorization_header_missing(endpoint_state):
    resp = _client().get(WHOAMI_PATH)

    assert resp.status_code == 401
    endpoint_state.verify_token.assert_not_awaited()


@pytest.mark.parametrize(
    "header_value",
    ["Basic dXNlcjpwYXNz", "Bearer", "Bearer   ", ""],
)
def test_whoami_returns_401_for_malformed_authorization_header(
    endpoint_state, header_value
):
    resp = _client().get(WHOAMI_PATH, headers={"Authorization": header_value})

    assert resp.status_code == 401
    endpoint_state.verify_token.assert_not_awaited()


@pytest.mark.parametrize(
    "error_reason",
    ["Token expired", "Token revoked", "Token not found", "Invalid signing key"],
)
def test_whoami_returns_401_for_invalid_or_expired_token(endpoint_state, error_reason):
    endpoint_state.verify_token.return_value = TokenValidationResult(
        is_valid=False, error=error_reason
    )

    resp = _client().get(WHOAMI_PATH, headers={"Authorization": "Bearer bad-jwt"})

    assert resp.status_code == 401
    endpoint_state.verify_token.assert_awaited_once_with("bad-jwt")


def test_whoami_returns_503_when_auth_clock_not_set(endpoint_state):
    endpoint_state.verify_token.return_value = TokenValidationResult(
        is_valid=False, error=AUTH_CLOCK_NOT_SET
    )

    resp = _client().get(WHOAMI_PATH, headers={"Authorization": "Bearer valid-jwt"})

    assert resp.status_code == 503
    assert resp.json() == {
        "error": AUTH_CLOCK_NOT_SET,
        "message": "NTP needs set; cannot proceed",
    }


def test_whoami_rejects_query_parameter_token(endpoint_state):
    resp = _client().get(f"{WHOAMI_PATH}?token=valid-jwt")

    assert resp.status_code == 401
    endpoint_state.verify_token.assert_not_awaited()


def test_whoami_rejects_hmac_without_bearer_token(endpoint_state):
    resp = _client().get(WHOAMI_PATH, headers={"X-Request-Signature": "deadbeef"})

    assert resp.status_code == 401
    endpoint_state.verify_token.assert_not_awaited()
