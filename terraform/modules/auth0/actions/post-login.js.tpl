/**
 * Post-Login Action: Add Roles to Tokens
 * 
 * This action adds user roles to both the access token and ID token
 * as custom claims. This allows:
 * - Backend API to enforce role-based authorization
 * - Frontend to make UI decisions based on roles
 *
 * For TUK's own API clients it also adds the email and email_verified flag to
 * the access token, so the API can record when a member verifies their address.
 */

exports.onExecutePostLogin = async (event, api) => {
  const namespace = '${namespace}';
  const roles = (event.authorization || {}).roles || [];
  
  // Add roles to access token (for API authorization)
  api.accessToken.setCustomClaim(namespace + 'roles', roles);
  
  // Add roles to ID token (for frontend UI decisions)
  api.idToken.setCustomClaim(namespace + 'roles', roles);

  // Let the API learn when a member verifies their email (it sets
  // user.email_valid only when this email matches the one it holds).
  // Third-party clients never get the email this way.
  const firstPartyClientIds = ${first_party_api_client_ids};
  if (firstPartyClientIds.includes(event.client.client_id)) {
    api.accessToken.setCustomClaim(namespace + 'email', event.user.email || null);
    api.accessToken.setCustomClaim(namespace + 'email_verified', event.user.email_verified === true);
  }
};

