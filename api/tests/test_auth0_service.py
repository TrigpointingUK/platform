"""
Unit tests for Auth0 service integration.
"""

from unittest.mock import Mock, call, patch

import pytest

from api.services.auth0_service import Auth0Service


class TestAuth0Service:
    """Test cases for Auth0Service."""

    def setup_method(self):
        """Set up test fixtures."""
        self.mock_credentials = {
            "client_id": "test-client-id",
            "client_secret": "test-client-secret",
            "audience": "https://test-domain.auth0.com/api/v2/",
            "domain": "test-domain.auth0.com",
        }

        self.mock_user_data = {
            "user_id": "auth0|123456789",
            "username": "testuser",
            "email": "test@example.com",
            "name": "Test User",
            "identities": [
                {
                    "connection": "Username-Password-Authentication",
                    "provider": "auth0",
                }
            ],
        }

    @patch("api.services.auth0_service.settings")
    def test_init_disabled(self, mock_settings):
        """Test service initialization when Auth0 is disabled."""
        # Auth0 is now always enabled and will raise exception if not configured
        mock_settings.AUTH0_TENANT_DOMAIN = None

        with pytest.raises(
            ValueError, match="AUTH0_TENANT_DOMAIN is required but not configured"
        ):
            Auth0Service()

    @patch("api.services.auth0_service.settings")
    def test_init_enabled(self, mock_settings):
        """Test service initialization when Auth0 is enabled."""
        # Auth0 is now always enabled
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_CONNECTION = "tme-users"

        service = Auth0Service()
        # Auth0 is now always enabled - no enabled attribute
        assert service.tenant_domain == "test-domain.auth0.com"
        assert service.connection == "tme-users"

    @patch("api.services.auth0_service.settings")
    def test_init_missing_config(self, mock_settings):
        """Test service initialization with missing configuration."""
        # Auth0 is now always enabled and will raise exception if not configured
        mock_settings.AUTH0_TENANT_DOMAIN = None
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        with pytest.raises(
            ValueError, match="AUTH0_TENANT_DOMAIN is required but not configured"
        ):
            Auth0Service()

    @patch("api.services.auth0_service.settings")
    def test_get_auth0_credentials_success(self, mock_settings):
        """Test successful retrieval of Auth0 credentials."""
        # Auth0 is now always enabled
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_M2M_CLIENT_ID = "test-client-id"
        mock_settings.AUTH0_M2M_CLIENT_SECRET = "test-client-secret"

        service = Auth0Service()
        result = service._get_auth0_credentials()

        expected_credentials = {
            "client_id": "test-client-id",
            "client_secret": "test-client-secret",
            "domain": "test-domain.auth0.com",
        }
        assert result == expected_credentials

    @patch("api.services.auth0_service.settings")
    def test_get_auth0_credentials_missing_credentials(self, mock_settings):
        """Test handling of missing credentials."""
        # Auth0 is now always enabled
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_M2M_CLIENT_ID = None  # Missing client ID
        mock_settings.AUTH0_M2M_CLIENT_SECRET = "test-client-secret"
        # Ensure deprecated fallbacks are not used
        mock_settings.AUTH0_M2M_CLIENT_ID = None
        mock_settings.AUTH0_M2M_CLIENT_SECRET = None

        service = Auth0Service()
        result = service._get_auth0_credentials()

        assert result is None

    # @patch("api.services.auth0_service.settings")
    # def test_get_auth0_credentials_disabled(self, mock_settings):
    #     """Test credentials retrieval when service is disabled."""
    #     # Auth0 is now always enabled - this test is no longer relevant

    #     service = Auth0Service()
    #     result = service._get_auth0_credentials()

    #     assert result is None

    @patch("requests.post")
    @patch("api.services.auth0_service.Auth0Service._get_auth0_credentials")
    @patch("api.services.auth0_service.settings")
    def test_get_access_token_success(self, mock_settings, mock_get_creds, mock_post):
        """Test successful access token retrieval."""
        # Auth0 is now always enabled
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        mock_get_creds.return_value = self.mock_credentials
        mock_response = Mock()
        mock_response.json.return_value = {
            "access_token": "test-access-token",
            "expires_in": 3600,
        }
        mock_response.raise_for_status.return_value = None
        mock_post.return_value = mock_response

        service = Auth0Service()
        result = service._get_access_token()

        assert result == "test-access-token"
        assert service._access_token == "test-access-token"
        assert service._token_expires_at is not None

    @patch("requests.post")
    @patch("api.services.auth0_service.Auth0Service._get_auth0_credentials")
    @patch("api.services.auth0_service.settings")
    def test_get_access_token_request_error(
        self, mock_settings, mock_get_creds, mock_post
    ):
        """Test handling of request errors during token retrieval."""
        # Auth0 is now always enabled
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        mock_get_creds.return_value = self.mock_credentials
        mock_post.side_effect = Exception("Request failed")

        service = Auth0Service()
        result = service._get_access_token()

        assert result is None

    @patch("requests.request")
    @patch("api.services.auth0_service.Auth0Service._get_access_token")
    @patch("api.services.auth0_service.settings")
    def test_make_auth0_request_success(
        self, mock_settings, mock_get_token, mock_request
    ):
        """Test successful Auth0 API request."""
        # Auth0 is now always enabled
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        mock_get_token.return_value = "test-token"
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"test": "data"}
        mock_request.return_value = mock_response

        service = Auth0Service()
        result = service._make_auth0_request("GET", "users")

        assert result == {"test": "data"}
        mock_request.assert_called_once()

    @patch("requests.request")
    @patch("api.services.auth0_service.Auth0Service._get_access_token")
    @patch("api.services.auth0_service.settings")
    def test_make_auth0_request_failure(
        self, mock_settings, mock_get_token, mock_request
    ):
        """Test handling of failed Auth0 API request."""
        # Auth0 is now always enabled
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        mock_get_token.return_value = "test-token"
        mock_response = Mock()
        mock_response.status_code = 400
        mock_response.text = "Bad Request"
        mock_request.return_value = mock_response

        service = Auth0Service()
        result = service._make_auth0_request("GET", "users")

        assert result is None

    @patch("api.services.auth0_service.Auth0Service._make_auth0_request")
    @patch("api.services.auth0_service.settings")
    def test_find_user_by_email_success(self, mock_settings, mock_request):
        """Test successful user search by email."""
        # Auth0 is now always enabled
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"
        mock_settings.AUTH0_CONNECTION = "Username-Password-Authentication"

        mock_request.return_value = [self.mock_user_data]

        service = Auth0Service()
        result = service.find_user_by_email("test@example.com")

        assert result == self.mock_user_data
        mock_request.assert_called_once_with(
            "GET", "users-by-email?email=test%40example.com"
        )

    @patch("api.services.auth0_service.Auth0Service._make_auth0_request")
    @patch("api.services.auth0_service.settings")
    def test_find_user_by_email_encodes_query_syntax(self, mock_settings, mock_request):
        """Search syntax in the email is sent as an encoded literal, not a query."""
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"
        mock_settings.AUTH0_CONNECTION = "Username-Password-Authentication"

        mock_request.return_value = []

        service = Auth0Service()
        result = service.find_user_by_email(' X" OR email:"Victim@Example.com&x=1 ')

        assert result is None
        mock_request.assert_called_once_with(
            "GET",
            "users-by-email?email=x%22%20or%20email%3A%22victim%40example.com%26x%3D1",
        )

    @patch("api.services.auth0_service.Auth0Service._make_auth0_request")
    @patch("api.services.auth0_service.settings")
    def test_update_user_email_success(self, mock_settings, mock_request):
        """Test successful email update and verification email trigger."""
        # Auth0 is now always enabled
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        mock_request.side_effect = [
            {"nickname": "legacy_user"},
            {"success": True},
            {"job_id": "job-123"},
        ]

        service = Auth0Service()
        result = service.update_user_email("auth0|123456789", "new@example.com")

        assert result is True
        # Should make three calls: get user + update email + send verification
        assert mock_request.call_count == 3
        mock_request.assert_has_calls(
            [
                call("GET", "users/auth0|123456789"),
                call(
                    "PATCH",
                    "users/auth0|123456789",
                    {
                        "email": "new@example.com",
                        "email_verified": False,
                        "name": "legacy_user",
                    },
                ),
                call(
                    "POST",
                    "jobs/verification-email",
                    {"user_id": "auth0|123456789"},
                ),
            ],
            any_order=False,
        )

    @patch("api.services.auth0_service.Auth0Service._make_auth0_request")
    @patch("api.services.auth0_service.settings")
    def test_update_user_email_failure(self, mock_settings, mock_request):
        """Test email update failure."""
        # Auth0 is now always enabled
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        mock_request.side_effect = [
            {"nickname": "legacy_user"},
            None,
        ]

        service = Auth0Service()
        result = service.update_user_email("auth0|123456789", "new@example.com")

        assert result is False
        assert mock_request.call_count == 2
        mock_request.assert_has_calls(
            [
                call("GET", "users/auth0|123456789"),
                call(
                    "PATCH",
                    "users/auth0|123456789",
                    {
                        "email": "new@example.com",
                        "email_verified": False,
                        "name": "legacy_user",
                    },
                ),
            ],
            any_order=False,
        )

    @patch("api.services.auth0_service.Auth0Service._make_auth0_request")
    @patch("api.services.auth0_service.settings")
    def test_update_user_picture_success(self, mock_settings, mock_request):
        """Test successful picture URL update."""
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        mock_request.return_value = {"picture": "https://example.com/avatar.jpg"}

        service = Auth0Service()
        result = service.update_user_picture(
            "auth0|123456789", "https://example.com/avatar.jpg"
        )

        assert result is True
        mock_request.assert_called_once_with(
            "PATCH",
            "users/auth0|123456789",
            {"picture": "https://example.com/avatar.jpg"},
        )

    @patch("api.services.auth0_service.Auth0Service._make_auth0_request")
    @patch("api.services.auth0_service.settings")
    def test_update_user_picture_failure(self, mock_settings, mock_request):
        """Test picture URL update failure."""
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        mock_request.return_value = None

        service = Auth0Service()
        result = service.update_user_picture(
            "auth0|123456789", "https://example.com/avatar.jpg"
        )

        assert result is False

    @patch("api.services.auth0_service.Auth0Service._make_auth0_request")
    @patch("api.services.auth0_service.settings")
    def test_list_user_grants_success(self, mock_settings, mock_request):
        """Test listing a user's authorisation grants."""
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        grants = [{"id": "gnt_1", "clientID": "abc", "scope": ["openid"]}]
        mock_request.return_value = grants

        service = Auth0Service()
        result = service.list_user_grants("auth0|123456789")

        assert result == grants
        # user_id must be URL-encoded (the pipe becomes %7C)
        endpoint = mock_request.call_args[0][1]
        assert "auth0%7C123456789" in endpoint
        assert endpoint.startswith("grants?user_id=")

    @patch("api.services.auth0_service.Auth0Service._make_auth0_request")
    @patch("api.services.auth0_service.settings")
    def test_list_user_grants_failure(self, mock_settings, mock_request):
        """Test grant listing when the Management API call fails."""
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        mock_request.return_value = None

        service = Auth0Service()
        assert service.list_user_grants("auth0|123456789") is None

    @patch("api.services.auth0_service.Auth0Service._make_auth0_request")
    @patch("api.services.auth0_service.settings")
    def test_delete_user_grant_success(self, mock_settings, mock_request):
        """Test deleting an authorisation grant."""
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        mock_request.return_value = {}

        service = Auth0Service()
        assert service.delete_user_grant("gnt_1") is True
        mock_request.assert_called_once_with("DELETE", "grants/gnt_1")

    @patch("api.services.auth0_service.Auth0Service._make_auth0_request")
    @patch("api.services.auth0_service.settings")
    def test_delete_user_grant_failure(self, mock_settings, mock_request):
        """Test grant deletion when the Management API call fails."""
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        mock_request.return_value = None

        service = Auth0Service()
        assert service.delete_user_grant("gnt_1") is False

    @patch("api.services.auth0_service.Auth0Service._make_auth0_request")
    @patch("api.services.auth0_service.settings")
    def test_get_client_names(self, mock_settings, mock_request):
        """Test fetching the client_id -> name mapping."""
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        mock_request.return_value = [
            {"client_id": "abc", "name": "tuk-pillarpoint"},
            {"client_id": "def", "name": "tuk-web"},
            {"name": "missing-id-ignored"},
        ]

        service = Auth0Service()
        assert service.get_client_names() == {
            "abc": "tuk-pillarpoint",
            "def": "tuk-web",
        }

    @patch("api.services.auth0_service.Auth0Service._make_auth0_request")
    @patch("api.services.auth0_service.settings")
    def test_get_client_names_failure(self, mock_settings, mock_request):
        """Test client name fetch failure returns empty mapping."""
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_SECRET_NAME = "test-secret"

        mock_request.return_value = None

        service = Auth0Service()
        assert service.get_client_names() == {}


@patch("api.services.auth0_service.Auth0Service.find_user_by_email", return_value=None)
@patch("api.services.auth0_service.Auth0Service._make_auth0_request")
@patch("api.services.auth0_service.settings")
def test_admin_migration_creates_verified_user_without_verification_email(
    mock_settings, mock_request, _mock_find
):
    """An admin has confirmed the address, so Auth0 should treat it as verified."""
    mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
    mock_settings.AUTH0_SECRET_NAME = "test-secret"
    mock_settings.AUTH0_CONNECTION = "Username-Password-Authentication"
    mock_request.return_value = {"user_id": "auth0|new123"}

    service = Auth0Service()
    service.create_user_for_admin_migration(
        username="member", email="member@example.com", legacy_user_id=42
    )

    assert mock_request.call_count == 1
    method, endpoint, body = mock_request.call_args.args
    assert (method, endpoint) == ("POST", "users")
    assert body["email_verified"] is True
    assert body["verify_email"] is False
    # Real names are public-profile fields in TUK only, never stored in Auth0.
    assert "given_name" not in body
    assert "family_name" not in body


class TestUserBlocking:
    """get_user_blocked_state / set_user_blocked (security audit run-2 #6)."""

    @pytest.fixture
    def service(self):
        with patch("api.services.auth0_service.settings") as mock_settings:
            mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
            mock_settings.AUTH0_CONNECTION = "Username-Password-Authentication"
            yield Auth0Service()

    @pytest.mark.parametrize(
        "response, expected",
        [
            ({"blocked": True}, "blocked"),
            ({"blocked": False}, "active"),
            ({}, "active"),
        ],
    )
    def test_blocked_state(self, service, response, expected):
        with patch.object(
            service, "_make_auth0_request", return_value=response
        ) as mock_request:
            assert service.get_user_blocked_state("auth0|abc") == expected
        mock_request.assert_called_once_with(
            "GET", "users/auth0%7Cabc?fields=user_id,blocked&include_fields=true"
        )

    def test_blocked_state_missing_on_404(self, service):
        def not_found(*_args):
            service._last_error = {"status_code": 404, "error_response": {}}
            return None

        with patch.object(service, "_make_auth0_request", side_effect=not_found):
            assert service.get_user_blocked_state("auth0|abc") == "missing"

    def test_blocked_state_none_on_other_failure(self, service):
        def failed(*_args):
            service._last_error = {"status_code": 429, "error_response": {}}
            return None

        with patch.object(service, "_make_auth0_request", side_effect=failed):
            assert service.get_user_blocked_state("auth0|abc") is None

    @pytest.mark.parametrize("blocked", [True, False])
    def test_set_user_blocked(self, service, blocked):
        with patch.object(
            service, "_make_auth0_request", return_value={"user_id": "auth0|abc"}
        ) as mock_request:
            assert service.set_user_blocked("auth0|abc", blocked) is True
        mock_request.assert_called_once_with(
            "PATCH", "users/auth0%7Cabc", {"blocked": blocked}
        )

    def test_set_user_blocked_failure(self, service):
        with patch.object(service, "_make_auth0_request", return_value=None):
            assert service.set_user_blocked("auth0|abc", True) is False

    def test_disabled_service_fails_closed(self):
        from api.services.auth0_service import DisabledAuth0Service

        disabled = DisabledAuth0Service()
        assert disabled.get_user_blocked_state("auth0|abc") is None
        assert disabled.set_user_blocked("auth0|abc", True) is False


def test_blocked_state_ignores_stale_404():
    """A token or network failure after an earlier 404 is not 'missing'."""
    with patch("api.services.auth0_service.settings") as mock_settings:
        mock_settings.AUTH0_TENANT_DOMAIN = "test-domain.auth0.com"
        mock_settings.AUTH0_CONNECTION = "Username-Password-Authentication"
        service = Auth0Service()
    service._last_error = {"status_code": 404, "error_response": {}}
    with patch.object(service, "_get_access_token", return_value=None):
        assert service.get_user_blocked_state("auth0|abc") is None
