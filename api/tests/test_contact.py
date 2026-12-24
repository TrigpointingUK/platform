"""
Tests for contact form endpoint.
"""

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.core.config import settings
from api.crud.user import create_user
from api.models.user import User
from api.services import rate_limiter

CONTACT_URL = f"{settings.API_V1_STR}/admin/contact"
VALID_CONTACT = {
    "name": "Jane Smith",
    "email": "jane@example.com",
    "subject": "Test Subject",
    "message": "This is a test message",
}


@pytest.fixture(autouse=True)
def _isolated_rate_limiter(monkeypatch):
    """Use fresh in-process counters so tests don't share contact limits."""
    monkeypatch.setattr(rate_limiter, "get_redis_client", lambda: None)
    rate_limiter._local_counts.clear()
    yield
    rate_limiter._local_counts.clear()


@pytest.fixture
def test_user(db: Session):
    """Create a test user with unique username."""
    import uuid

    unique_name = f"testuser_{uuid.uuid4().hex[:8]}"
    user = create_user(
        db=db,
        username=unique_name,
        email=f"{unique_name}@example.com",
        auth0_user_id=f"auth0|{unique_name}",
    )
    return user


class TestContactEndpoint:
    """Test contact form submission endpoint."""

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_submit_contact_unauthenticated_success(
        self, mock_email_service: MagicMock, client: TestClient
    ):
        """Test successful contact form submission without authentication."""
        mock_email_service.send_contact_email.return_value = True

        response = client.post(
            f"{settings.API_V1_STR}/admin/contact",
            json={
                "name": "John Doe",
                "email": "john@example.com",
                "subject": "Test Subject",
                "message": "This is a test message",
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "successfully" in data["message"].lower()

        # Verify email service was called correctly
        mock_email_service.send_contact_email.assert_called_once()
        call_args = mock_email_service.send_contact_email.call_args
        assert call_args.kwargs["to_email"] == "trigpointing@teasel.org"
        assert call_args.kwargs["reply_to"] == "john@example.com"
        assert call_args.kwargs["subject"] == "Test Subject"
        assert call_args.kwargs["message"] == "This is a test message"
        assert call_args.kwargs["name"] == "John Doe"
        assert call_args.kwargs["user_id"] is None
        assert call_args.kwargs["auth0_user_id"] is None
        assert call_args.kwargs["username"] is None

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_submit_contact_authenticated_success(
        self,
        mock_email_service: MagicMock,
        client: TestClient,
        db: Session,
        test_user: User,
    ):
        """Test successful contact form submission with authentication."""
        mock_email_service.send_contact_email.return_value = True

        with patch("api.api.deps.auth0_validator.validate_auth0_token") as mock_token:
            mock_token.return_value = {
                "token_type": "auth0",
                "auth0_user_id": test_user.auth0_user_id,
                "sub": test_user.auth0_user_id,
                "nickname": "testuser",
                "name": "Test User",
                "scope": "api:write",
            }

            response = client.post(
                f"{settings.API_V1_STR}/admin/contact",
                json={
                    "name": "John Doe",
                    "email": "john@example.com",
                    "subject": "Test Subject",
                    "message": "This is a test message",
                    # These should be ignored/overridden by backend
                    "user_id": 99999,
                    "auth0_user_id": "fake_id",
                    "username": "fake_username",
                },
                headers={"Authorization": "Bearer mock_token"},
            )

            assert response.status_code == 200
            data = response.json()
            assert data["success"] is True

            # Verify email service was called with correct user info from token/db
            mock_email_service.send_contact_email.assert_called_once()
            call_args = mock_email_service.send_contact_email.call_args
            assert call_args.kwargs["user_id"] == test_user.id
            assert call_args.kwargs["auth0_user_id"] == test_user.auth0_user_id
            assert call_args.kwargs["username"] == "testuser"  # nickname from token
            # User-provided values should be overridden
            assert call_args.kwargs["user_id"] != 99999
            assert call_args.kwargs["auth0_user_id"] != "fake_id"
            assert call_args.kwargs["username"] != "fake_username"

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_submit_contact_authenticated_no_nickname(
        self,
        mock_email_service: MagicMock,
        client: TestClient,
        db: Session,
        test_user: User,
    ):
        """Test authenticated submission when token has no nickname (uses name or db username)."""
        mock_email_service.send_contact_email.return_value = True

        with patch("api.api.deps.auth0_validator.validate_auth0_token") as mock_token:
            mock_token.return_value = {
                "token_type": "auth0",
                "auth0_user_id": test_user.auth0_user_id,
                "sub": test_user.auth0_user_id,
                "name": "Token Name",
                # No nickname
                "scope": "api:write",
            }

            response = client.post(
                f"{settings.API_V1_STR}/admin/contact",
                json={
                    "name": "John Doe",
                    "email": "john@example.com",
                    "subject": "Test Subject",
                    "message": "This is a test message",
                },
                headers={"Authorization": "Bearer mock_token"},
            )

            assert response.status_code == 200

            # Should use name from token as fallback
            call_args = mock_email_service.send_contact_email.call_args
            assert call_args.kwargs["username"] == "Token Name"

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_submit_contact_authenticated_fallback_to_db_username(
        self,
        mock_email_service: MagicMock,
        client: TestClient,
        db: Session,
        test_user: User,
    ):
        """Test authenticated submission when token has neither nickname nor name (uses db username)."""
        mock_email_service.send_contact_email.return_value = True

        with patch("api.api.deps.auth0_validator.validate_auth0_token") as mock_token:
            mock_token.return_value = {
                "token_type": "auth0",
                "auth0_user_id": test_user.auth0_user_id,
                "sub": test_user.auth0_user_id,
                # No nickname or name
                "scope": "api:write",
            }

            response = client.post(
                f"{settings.API_V1_STR}/admin/contact",
                json={
                    "name": "John Doe",
                    "email": "john@example.com",
                    "subject": "Test Subject",
                    "message": "This is a test message",
                },
                headers={"Authorization": "Bearer mock_token"},
            )

            assert response.status_code == 200

            # Should fallback to database username
            call_args = mock_email_service.send_contact_email.call_args
            assert call_args.kwargs["username"] == test_user.name

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_submit_contact_anonymous_cannot_claim_identity(
        self, mock_email_service: MagicMock, client: TestClient
    ):
        """Anonymous senders' identity fields are dropped and flagged as anonymous."""
        mock_email_service.send_contact_email.return_value = True

        response = client.post(
            f"{settings.API_V1_STR}/admin/contact",
            json={
                "name": "Jane Smith",
                "email": "jane@example.com",
                "subject": "Test Subject",
                "message": "This is a test message",
                "user_id": 4,
                "auth0_user_id": "auth0|victim",
                "username": "victim",
            },
        )

        assert response.status_code == 200
        kwargs = mock_email_service.send_contact_email.call_args.kwargs
        # Anonymous senders keep their typed name and email
        assert kwargs["name"] == "Jane Smith"
        assert kwargs["reply_to"] == "jane@example.com"
        # ...but may not claim a member identity
        assert kwargs["user_id"] is None
        assert kwargs["auth0_user_id"] is None
        assert kwargs["username"] is None
        assert kwargs["sender_status"].startswith("ANONYMOUS")

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_submit_contact_invalid_token_is_anonymous(
        self, mock_email_service: MagicMock, client: TestClient
    ):
        """An invalid token is treated as anonymous, not trusted."""
        mock_email_service.send_contact_email.return_value = True

        with patch(
            "api.api.deps.auth0_validator.validate_auth0_token",
            side_effect=Exception("bad token"),
        ):
            response = client.post(
                f"{settings.API_V1_STR}/admin/contact",
                json={
                    "name": "Jane Smith",
                    "email": "jane@example.com",
                    "subject": "Test Subject",
                    "message": "This is a test message",
                    "user_id": 4,
                    "username": "victim",
                },
                headers={"Authorization": "Bearer junk"},
            )

        assert response.status_code == 200
        kwargs = mock_email_service.send_contact_email.call_args.kwargs
        assert kwargs["user_id"] is None
        assert kwargs["username"] is None
        assert kwargs["sender_status"].startswith("ANONYMOUS")

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_submit_contact_signed_in_values_match_profile(
        self,
        mock_email_service: MagicMock,
        client: TestClient,
        db: Session,
        test_user: User,
    ):
        """Pre-filled profile name and email (modulo case/whitespace) count as a match."""
        mock_email_service.send_contact_email.return_value = True
        setattr(test_user, "firstname", "Ada")
        setattr(test_user, "surname", "Lovelace")
        db.commit()

        with patch("api.api.deps.auth0_validator.validate_auth0_token") as mock_token:
            mock_token.return_value = {
                "token_type": "auth0",
                "auth0_user_id": test_user.auth0_user_id,
                "sub": test_user.auth0_user_id,
                "scope": "api:write",
            }
            response = client.post(
                f"{settings.API_V1_STR}/admin/contact",
                json={
                    "name": "ada  lovelace",
                    "email": str(test_user.email).upper(),
                    "subject": "Test Subject",
                    "message": "This is a test message",
                },
                headers={"Authorization": "Bearer mock_token"},
            )

        assert response.status_code == 200
        status_line = mock_email_service.send_contact_email.call_args.kwargs[
            "sender_status"
        ]
        assert status_line.startswith("Signed in")
        assert "match" in status_line
        assert "DIFFER" not in status_line

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_submit_contact_signed_in_auth0_fallback_values_match(
        self,
        mock_email_service: MagicMock,
        client: TestClient,
        db: Session,
        test_user: User,
    ):
        """The SPA's Auth0 fallback values (token name/email) also count as a match."""
        mock_email_service.send_contact_email.return_value = True

        with patch("api.api.deps.auth0_validator.validate_auth0_token") as mock_token:
            mock_token.return_value = {
                "token_type": "auth0",
                "auth0_user_id": test_user.auth0_user_id,
                "sub": test_user.auth0_user_id,
                "name": "Token Name",
                "email": "token@example.com",
                "scope": "api:write",
            }
            response = client.post(
                f"{settings.API_V1_STR}/admin/contact",
                json={
                    "name": "Token Name",
                    "email": "token@example.com",
                    "subject": "Test Subject",
                    "message": "This is a test message",
                },
                headers={"Authorization": "Bearer mock_token"},
            )

        assert response.status_code == 200
        status_line = mock_email_service.send_contact_email.call_args.kwargs[
            "sender_status"
        ]
        assert "DIFFER" not in status_line

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_submit_contact_signed_in_values_differ_from_profile(
        self,
        mock_email_service: MagicMock,
        client: TestClient,
        db: Session,
        test_user: User,
    ):
        """Edited name/email are sent as typed, and the email says they differ."""
        mock_email_service.send_contact_email.return_value = True
        setattr(test_user, "firstname", "Ada")
        setattr(test_user, "surname", "Lovelace")
        db.commit()

        with patch("api.api.deps.auth0_validator.validate_auth0_token") as mock_token:
            mock_token.return_value = {
                "token_type": "auth0",
                "auth0_user_id": test_user.auth0_user_id,
                "sub": test_user.auth0_user_id,
                "scope": "api:write",
            }
            response = client.post(
                f"{settings.API_V1_STR}/admin/contact",
                json={
                    "name": "Augusta King",
                    "email": "new-address@example.com",
                    "subject": "Test Subject",
                    "message": "This is a test message",
                },
                headers={"Authorization": "Bearer mock_token"},
            )

        assert response.status_code == 200
        kwargs = mock_email_service.send_contact_email.call_args.kwargs
        # Corrected values are passed through unchanged
        assert kwargs["name"] == "Augusta King"
        assert kwargs["reply_to"] == "new-address@example.com"
        status_line = kwargs["sender_status"]
        assert status_line.startswith("Signed in")
        assert "DIFFER" in status_line
        assert "name (profile: Ada Lovelace)" in status_line
        assert f"email (profile: {test_user.email})" in status_line

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_submit_contact_signed_in_only_email_differs(
        self,
        mock_email_service: MagicMock,
        client: TestClient,
        db: Session,
        test_user: User,
    ):
        """Only the field that was changed is reported as differing."""
        mock_email_service.send_contact_email.return_value = True

        with patch("api.api.deps.auth0_validator.validate_auth0_token") as mock_token:
            mock_token.return_value = {
                "token_type": "auth0",
                "auth0_user_id": test_user.auth0_user_id,
                "sub": test_user.auth0_user_id,
                "scope": "api:write",
            }
            response = client.post(
                f"{settings.API_V1_STR}/admin/contact",
                json={
                    "name": str(test_user.name),
                    "email": "new-address@example.com",
                    "subject": "Test Subject",
                    "message": "This is a test message",
                },
                headers={"Authorization": "Bearer mock_token"},
            )

        assert response.status_code == 200
        status_line = mock_email_service.send_contact_email.call_args.kwargs[
            "sender_status"
        ]
        assert "DIFFER" in status_line
        assert "email (profile:" in status_line
        assert "name (profile:" not in status_line

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_submit_contact_email_service_failure(
        self, mock_email_service: MagicMock, client: TestClient
    ):
        """Test contact form submission when email service fails."""
        mock_email_service.send_contact_email.return_value = False

        response = client.post(
            f"{settings.API_V1_STR}/admin/contact",
            json={
                "name": "John Doe",
                "email": "john@example.com",
                "subject": "Test Subject",
                "message": "This is a test message",
            },
        )

        assert response.status_code == 500
        assert "Failed to send email" in response.json()["detail"]

    def test_submit_contact_missing_fields(self, client: TestClient):
        """Test contact form submission with missing required fields."""
        response = client.post(
            f"{settings.API_V1_STR}/admin/contact",
            json={
                "name": "John Doe",
                # Missing email, subject, message
            },
        )

        assert response.status_code == 422  # Validation error

    def test_submit_contact_invalid_email(self, client: TestClient):
        """Test contact form submission with invalid email format."""
        response = client.post(
            f"{settings.API_V1_STR}/admin/contact",
            json={
                "name": "John Doe",
                "email": "not-an-email",
                "subject": "Test Subject",
                "message": "This is a test message",
            },
        )

        assert response.status_code == 422  # Validation error

    def test_submit_contact_empty_fields(self, client: TestClient):
        """Test contact form submission with empty required fields."""
        response = client.post(
            f"{settings.API_V1_STR}/admin/contact",
            json={
                "name": "",
                "email": "john@example.com",
                "subject": "Test Subject",
                "message": "This is a test message",
            },
        )

        assert response.status_code == 422  # Validation error

    def test_submit_contact_too_long_fields(self, client: TestClient):
        """Test contact form submission with fields exceeding max length."""
        response = client.post(
            f"{settings.API_V1_STR}/admin/contact",
            json={
                "name": "A" * 101,  # Exceeds max_length=100
                "email": "john@example.com",
                "subject": "Test Subject",
                "message": "This is a test message",
            },
        )

        assert response.status_code == 422  # Validation error

        response = client.post(
            f"{settings.API_V1_STR}/admin/contact",
            json={
                "name": "John Doe",
                "email": "john@example.com",
                "subject": "A" * 201,  # Exceeds max_length=200
                "message": "This is a test message",
            },
        )

        assert response.status_code == 422  # Validation error

        response = client.post(
            f"{settings.API_V1_STR}/admin/contact",
            json={
                "name": "John Doe",
                "email": "john@example.com",
                "subject": "Test Subject",
                "message": "A" * 5001,  # Exceeds max_length=5000
            },
        )

        assert response.status_code == 422  # Validation error


class TestContactRateLimits:
    """The contact form caps SES sends per sender and overall."""

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_anonymous_sender_limited_per_ip(
        self, mock_email_service: MagicMock, client: TestClient
    ):
        """An anonymous IP gets 429 after the per-sender limit, with Retry-After."""
        from api.api.v1.endpoints.admin import CONTACT_LIMIT_PER_SENDER

        mock_email_service.send_contact_email.return_value = True
        headers = {"CF-Connecting-IP": "203.0.113.7"}

        for _ in range(CONTACT_LIMIT_PER_SENDER):
            response = client.post(CONTACT_URL, json=VALID_CONTACT, headers=headers)
            assert response.status_code == 200

        response = client.post(CONTACT_URL, json=VALID_CONTACT, headers=headers)
        assert response.status_code == 429
        assert int(response.headers["Retry-After"]) >= 1
        assert (
            mock_email_service.send_contact_email.call_count == CONTACT_LIMIT_PER_SENDER
        )

        # A different IP is unaffected
        response = client.post(
            CONTACT_URL,
            json=VALID_CONTACT,
            headers={"CF-Connecting-IP": "203.0.113.8"},
        )
        assert response.status_code == 200

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_anonymous_ipv6_sender_limited_per_64(
        self, mock_email_service: MagicMock, client: TestClient
    ):
        """A new address in the same IPv6 /64 doesn't get a fresh allowance."""
        from api.api.v1.endpoints.admin import CONTACT_LIMIT_PER_SENDER

        mock_email_service.send_contact_email.return_value = True

        for i in range(CONTACT_LIMIT_PER_SENDER):
            response = client.post(
                CONTACT_URL,
                json=VALID_CONTACT,
                headers={"CF-Connecting-IP": f"2001:db8:1:2::{i + 1:x}"},
            )
            assert response.status_code == 200

        response = client.post(
            CONTACT_URL,
            json=VALID_CONTACT,
            headers={"CF-Connecting-IP": "2001:db8:1:2:ffff:ffff:ffff:ffff"},
        )
        assert response.status_code == 429
        assert (
            mock_email_service.send_contact_email.call_count == CONTACT_LIMIT_PER_SENDER
        )

        # The next /64 along is a different sender
        response = client.post(
            CONTACT_URL,
            json=VALID_CONTACT,
            headers={"CF-Connecting-IP": "2001:db8:1:3::1"},
        )
        assert response.status_code == 200

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_x_forwarded_for_does_not_bypass_limit(
        self, mock_email_service: MagicMock, client: TestClient
    ):
        """Rotating X-Forwarded-For does not give a fresh per-sender allowance."""
        from api.api.v1.endpoints.admin import CONTACT_LIMIT_PER_SENDER

        mock_email_service.send_contact_email.return_value = True

        statuses = [
            client.post(
                CONTACT_URL,
                json=VALID_CONTACT,
                headers={"X-Forwarded-For": f"198.51.100.{i}"},
            ).status_code
            for i in range(CONTACT_LIMIT_PER_SENDER + 1)
        ]
        assert statuses[-1] == 429

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_signed_in_sender_limited_per_user(
        self,
        mock_email_service: MagicMock,
        client: TestClient,
        test_user: User,
    ):
        """A signed-in member is limited per user, whatever IP they come from."""
        from api.api.v1.endpoints.admin import CONTACT_LIMIT_PER_SENDER

        mock_email_service.send_contact_email.return_value = True

        with patch("api.api.deps.auth0_validator.validate_auth0_token") as mock_token:
            mock_token.return_value = {
                "token_type": "auth0",
                "auth0_user_id": test_user.auth0_user_id,
                "sub": test_user.auth0_user_id,
                "scope": "api:write",
            }
            statuses = [
                client.post(
                    CONTACT_URL,
                    json=VALID_CONTACT,
                    headers={
                        "Authorization": "Bearer mock_token",
                        "CF-Connecting-IP": f"203.0.113.{i + 1}",
                    },
                ).status_code
                for i in range(CONTACT_LIMIT_PER_SENDER + 1)
            ]

        assert statuses[:-1] == [200] * CONTACT_LIMIT_PER_SENDER
        assert statuses[-1] == 429

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_global_limit_across_many_ips(
        self, mock_email_service: MagicMock, client: TestClient
    ):
        """Spreading sends over many IPs still hits the global cap."""
        from api.api.v1.endpoints.admin import CONTACT_LIMIT_GLOBAL

        mock_email_service.send_contact_email.return_value = True

        def send_from(i: int) -> int:
            return client.post(
                CONTACT_URL,
                json=VALID_CONTACT,
                headers={"CF-Connecting-IP": f"10.0.{i // 250}.{i % 250 + 1}"},
            ).status_code

        statuses = [send_from(i) for i in range(CONTACT_LIMIT_GLOBAL)]
        assert statuses == [200] * CONTACT_LIMIT_GLOBAL

        response_status = send_from(CONTACT_LIMIT_GLOBAL)
        assert response_status == 429
        assert mock_email_service.send_contact_email.call_count == CONTACT_LIMIT_GLOBAL

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_blocked_sender_does_not_use_global_allowance(
        self, mock_email_service: MagicMock, client: TestClient
    ):
        """Requests refused by the per-sender limit are not charged globally."""
        from api.api.v1.endpoints.admin import (
            CONTACT_LIMIT_GLOBAL,
            CONTACT_LIMIT_PER_SENDER,
        )

        mock_email_service.send_contact_email.return_value = True
        spammer = {"CF-Connecting-IP": "203.0.113.66"}

        for _ in range(CONTACT_LIMIT_GLOBAL * 2):
            client.post(CONTACT_URL, json=VALID_CONTACT, headers=spammer)

        # Only the spammer's allowed sends counted towards the global cap,
        # so another sender can still get through.
        assert CONTACT_LIMIT_PER_SENDER < CONTACT_LIMIT_GLOBAL
        response = client.post(
            CONTACT_URL,
            json=VALID_CONTACT,
            headers={"CF-Connecting-IP": "203.0.113.67"},
        )
        assert response.status_code == 200

    @patch("api.api.v1.endpoints.admin.email_service")
    def test_invalid_body_not_counted(
        self, mock_email_service: MagicMock, client: TestClient
    ):
        """Validation failures happen before the limiter, so they don't count."""
        from api.api.v1.endpoints.admin import CONTACT_LIMIT_PER_SENDER

        mock_email_service.send_contact_email.return_value = True
        headers = {"CF-Connecting-IP": "203.0.113.9"}

        for _ in range(CONTACT_LIMIT_PER_SENDER + 2):
            response = client.post(CONTACT_URL, json={"name": "x"}, headers=headers)
            assert response.status_code == 422

        response = client.post(CONTACT_URL, json=VALID_CONTACT, headers=headers)
        assert response.status_code == 200
