"""
Comprehensive tests for core security functions.
"""

from api.core.security import (
    extract_scopes,
)


class TestSecurityFunctions:
    """Test cases for core security functions."""

    def test_extract_scopes_valid_token(self):
        """Test extracting scopes from a valid JWT token."""
        token_payload = {
            "scope": "api:read api:write api:admin",
            "token_type": "auth0",
        }
        scopes = extract_scopes(token_payload)
        assert scopes == {"api:read", "api:write", "api:admin"}

    def test_extract_scopes_empty_scope(self):
        """Test extracting scopes from token with empty scope."""
        token_payload = {"scope": "", "token_type": "auth0"}
        scopes = extract_scopes(token_payload)
        assert scopes == set()

    def test_extract_scopes_no_scope_key(self):
        """Test extracting scopes from token without scope key."""
        token_payload = {"token_type": "auth0"}
        scopes = extract_scopes(token_payload)
        assert scopes == set()

    def test_extract_scopes_whitespace_scope(self):
        """Test extracting scopes with whitespace."""
        token_payload = {
            "scope": "  api:read   api:write  api:admin  ",
            "token_type": "auth0",
        }
        scopes = extract_scopes(token_payload)
        assert scopes == {"api:read", "api:write", "api:admin"}
