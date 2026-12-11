"""
Authorisation tests for the chat endpoint.

The Text-to-SQL tool can reach tables holding personal data, so the endpoint
is restricted to tokens carrying the api:admin scope.
"""

from unittest.mock import patch

import pytest

from api.api.v1.endpoints import chat as chat_endpoint

BODY = {"messages": [{"role": "user", "content": "How many trigs are there?"}]}


@pytest.fixture(autouse=True)
def _chat_configured(monkeypatch):
    monkeypatch.setattr(chat_endpoint.settings, "OPENAI_API_KEY", "test-key")
    chat_endpoint._rate_limits.clear()
    yield
    chat_endpoint._rate_limits.clear()


def test_chat_rejects_anonymous(client):
    with patch.object(chat_endpoint, "stream_response") as stream:
        response = client.post("/v1/chat", json=BODY)

    assert response.status_code == 401
    stream.assert_not_called()


def test_chat_rejects_member_without_admin_scope(client, test_user):
    with patch.object(chat_endpoint, "stream_response") as stream:
        response = client.post(
            "/v1/chat",
            json=BODY,
            headers={"Authorization": f"Bearer auth0_user_{test_user.id}"},
        )

    assert response.status_code == 403
    stream.assert_not_called()


def test_chat_allows_admin(client, test_user):
    events = iter([{"type": "text_delta", "text": "Lots."}, {"type": "done"}])
    with patch.object(chat_endpoint, "stream_response", return_value=events):
        response = client.post(
            "/v1/chat", json=BODY, headers={"Authorization": "Bearer auth0_admin"}
        )

    assert response.status_code == 200
    assert '"text": "Lots."' in response.text


def test_chat_rate_limit_ignores_forwarded_for(client, test_user):
    """A spoofed X-Forwarded-For must not reset the per-user limit."""
    headers = {"Authorization": "Bearer auth0_admin"}
    with patch.object(chat_endpoint, "stream_response", return_value=iter([])):
        for i in range(chat_endpoint.MAX_REQUESTS_PER_MINUTE):
            response = client.post(
                "/v1/chat",
                json=BODY,
                headers={**headers, "X-Forwarded-For": f"10.0.0.{i}"},
            )
            assert response.status_code == 200

        response = client.post(
            "/v1/chat",
            json=BODY,
            headers={**headers, "X-Forwarded-For": "10.0.0.250"},
        )

    assert response.status_code == 429
