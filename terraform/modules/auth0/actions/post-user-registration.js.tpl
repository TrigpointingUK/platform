/**
 * Auth0 Post User Registration Action for ${environment}
 *
 * This Action is triggered after a user successfully registers via Auth0.
 * It provisions the user in the FastAPI/PostgreSQL database via webhook.
 *
 * Flow:
 * 1. Generate nickname from email prefix
 * 2. Try to create user via POST /v1/users (authenticated with shared secret)
 * 3. On username collision (409), retry with random 6-digit suffix
 * 4. Up to 10 retries with different random suffixes
 * 5. Set final nickname in Auth0 user metadata
 *
 * On failure:
 * - Send Slack notification (if configured)
 * - Delete the Auth0 user to prevent orphaned accounts
 * - Throw error so user sees registration failed
 *
 * Environment Variables (from Secrets):
 * - FASTAPI_URL: Base URL of FastAPI (e.g., https://api.trigpointing.uk)
 * - WEBHOOK_SHARED_SECRET: Shared secret for webhook authentication
 * - AUTH0_DOMAIN: Auth0 tenant domain (e.g., trigpointing.eu.auth0.com)
 * - M2M_CLIENT_ID: Auth0 M2M client ID (for Management API only)
 * - M2M_CLIENT_SECRET: Auth0 M2M client secret (for Management API only)
 * - SLACK_WEBHOOK_URL: Slack incoming webhook URL for failure notifications (optional)
 */

exports.onExecutePostUserRegistration = async (event, api) => {
  const axios = require('axios');

  // Verify we have the webhook shared secret
  if (!event.secrets.WEBHOOK_SHARED_SECRET) {
    console.error('[${environment}] WEBHOOK_SHARED_SECRET not configured - cannot provision user');
    return;
  }

  // Skip admin-triggered manual migrations; the FastAPI endpoint handled DB updates.
  const manualMigration = event.user.app_metadata && event.user.app_metadata.manual_migration;
  if (manualMigration && manualMigration.trigger === 'admin') {
    console.log('[${environment}] Manual migration detected (admin trigger); skipping user provisioning action for', event.user.user_id);
    return;
  }

  // Step 1: Generate base nickname from email prefix
  // Auth0 signup only collects email/password by default
  // Nickname allows spaces and special characters (unlike username)
  // The API refuses names that break its username rules, and a refusal here
  // deletes the new account, so tidy the name to fit them first.
  const baseNickname = tidyUsername(event.user.nickname || event.user.email.split('@')[0]);

  // Step 3-5: Try to create user, handling username collisions with random suffixes
  let nickname = baseNickname;
  let attempt = 0;
  const maxAttempts = 10;

  while (attempt < maxAttempts) {
    const payload = {
      username: nickname,  // Maps to user.name (nickname/display name)
      email: event.user.email,
      email_verified: event.user.email_verified === true,
      auth0_user_id: event.user.user_id
    };

    try {
      // Authenticate with shared secret
      const response = await axios.post(
        event.secrets.FASTAPI_URL + '/v1/users',
        payload,
        {
          headers: {
            'X-Webhook-Secret': event.secrets.WEBHOOK_SHARED_SECRET,
            'x-auth0-webhook': 'post-user-registration',
            'Content-Type': 'application/json'
          },
          timeout: 5000
        }
      );

      const databaseUserId = response.data.id;
      console.log('[${environment}] User provisioned successfully:', event.user.user_id, 'with nickname:', nickname, 'database ID:', databaseUserId);

      // Step 6: Update Auth0 user profile with nickname and name
      // This requires Management API access - get M2M token (not cached to avoid quota issues with retries)
      try {
        const mgmtTokenResponse = await axios.post(
          `https://$${event.secrets.AUTH0_DOMAIN}/oauth/token`,
          {
            grant_type: 'client_credentials',
            client_id: event.secrets.M2M_CLIENT_ID,
            client_secret: event.secrets.M2M_CLIENT_SECRET,
            audience: `https://$${event.secrets.AUTH0_DOMAIN}/api/v2/`
          },
          { headers: { 'Content-Type': 'application/json' }, timeout: 5000 }
        );

        // Update both Auth0 profile fields and app_metadata
        await axios.patch(
          `https://$${event.secrets.AUTH0_DOMAIN}/api/v2/users/$${encodeURIComponent(event.user.user_id)}`,
          {
            nickname: nickname,
            name: nickname,  // Set name to match nickname for consistency
            app_metadata: {
              database_user_id: databaseUserId,
              final_nickname: nickname,
              database_synced: new Date().toISOString()
            }
          },
          {
            headers: {
              'Authorization': `Bearer $${mgmtTokenResponse.data.access_token}`,
              'Content-Type': 'application/json'
            },
            timeout: 5000
          }
        );
        console.log('[${environment}] Updated Auth0 profile with nickname and name:', nickname);
      } catch (error) {
        console.error('[${environment}] Failed to update Auth0 profile:', error.response?.data || error.message);
        // Don't fail registration - user can update later
      }

      return; // Success!

    } catch (error) {
      if (error.response?.status === 409 &&
          error.response?.data?.detail?.toLowerCase().includes('username')) {
        // Username collision - generate random 6-digit suffix
        // This avoids predictable patterns and potential DoS attacks
        const randomSuffix = String(Math.floor(100000 + Math.random() * 900000));
        // Shorten the base so the suffixed name still fits the length limit
        const shortBase = Array.from(baseNickname)
          .slice(0, USERNAME_MAX_LENGTH - randomSuffix.length).join('').trim();
        nickname = `$${shortBase}$${randomSuffix}`;
        attempt++;
        console.log(`[${environment}] Username collision on attempt $${attempt}, trying: $${nickname}`);
      } else {
        // Other error - hard fail and delete the Auth0 user to prevent orphaned accounts
        const errorDetails = JSON.stringify(error.response?.data || error.message);
        console.error('[${environment}] User provisioning failed:', errorDetails);
        await notifySlackRegistrationFailure(event, 'Database provisioning failed', errorDetails);
        await deleteAuth0User(event, 'Database provisioning failed');
        throw new Error('Registration failed: Unable to provision user in database. Please try again or contact support.');
      }
    }
  }

  // Exhausted all username attempts - hard fail and delete Auth0 user
  console.error('[${environment}] Failed to find unique username after', maxAttempts, 'attempts for user:', event.user.user_id);
  await notifySlackRegistrationFailure(event, 'Username collision exhausted after ' + maxAttempts + ' attempts', 'All random suffixes collided with existing usernames');
  await deleteAuth0User(event, 'Username collision exhausted');
  throw new Error('Registration failed: Unable to find a unique username. Please try again or contact support.');
};

// Keep in step with api/utils/username.py
const USERNAME_MIN_LENGTH = 2;
const USERNAME_MAX_LENGTH = 30;

/**
 * Tidy a proposed username to fit the API's rules: 2-30 letters, marks,
 * digits, single spaces and . - _ ' ’ & ( ) , ! + /, with at least one letter
 * or digit. Anything else is dropped. If too little is left, the name becomes
 * "member", and the collision retry adds a random suffix when that is taken.
 * Lengths count code points, as Python's len() does.
 */
function tidyUsername(raw) {
  const tidied = String(raw || '')
    .normalize('NFC')
    .replace(/[^\p{L}\p{M}\p{N}\s.\-_'’&(),!+\/]/gu, '')
    .replace(/\s+/gu, ' ')
    .trim();
  const name = Array.from(tidied).slice(0, USERNAME_MAX_LENGTH).join('').trim();
  if (Array.from(name).length < USERNAME_MIN_LENGTH || !/[\p{L}\p{N}]/u.test(name)) {
    return 'member';
  }
  return name;
}

/**
 * Delete an Auth0 user when database provisioning fails.
 * This ensures we don't have orphaned Auth0 accounts without corresponding database records.
 */
async function deleteAuth0User(event, reason) {
  const axios = require('axios');

  console.log('[${environment}] Attempting to delete Auth0 user:', event.user.user_id, 'Reason:', reason);

  try {
    // Get M2M token for Management API
    const mgmtTokenResponse = await axios.post(
      `https://$${event.secrets.AUTH0_DOMAIN}/oauth/token`,
      {
        grant_type: 'client_credentials',
        client_id: event.secrets.M2M_CLIENT_ID,
        client_secret: event.secrets.M2M_CLIENT_SECRET,
        audience: `https://$${event.secrets.AUTH0_DOMAIN}/api/v2/`
      },
      { headers: { 'Content-Type': 'application/json' }, timeout: 5000 }
    );

    // Delete the user
    await axios.delete(
      `https://$${event.secrets.AUTH0_DOMAIN}/api/v2/users/$${encodeURIComponent(event.user.user_id)}`,
      {
        headers: {
          'Authorization': `Bearer $${mgmtTokenResponse.data.access_token}`,
          'Content-Type': 'application/json'
        },
        timeout: 5000
      }
    );

    console.log('[${environment}] Successfully deleted Auth0 user:', event.user.user_id);
  } catch (deleteError) {
    // Log but continue - we still want to throw the registration error
    // The orphaned Auth0 account will need manual cleanup
    console.error('[${environment}] CRITICAL: Failed to delete Auth0 user after provisioning failure:', event.user.user_id);
    console.error('[${environment}] Delete error:', deleteError.response?.data || deleteError.message);
    console.error('[${environment}] Manual cleanup required for orphaned Auth0 user:', event.user.user_id);
  }
}

/**
 * Send a Slack notification when registration fails.
 * This is independent of FastAPI, so will work even if FastAPI is unavailable.
 */
async function notifySlackRegistrationFailure(event, reason, errorDetails) {
  const axios = require('axios');

  if (!event.secrets.SLACK_WEBHOOK_URL) {
    console.log('[${environment}] SLACK_WEBHOOK_URL not configured - skipping notification');
    return;
  }

  const message = {
    text: `:warning: *Registration Failed* (${environment})`,
    blocks: [
      {
        type: "header",
        text: {
          type: "plain_text",
          text: ":warning: User Registration Failed",
          emoji: true
        }
      },
      {
        type: "section",
        fields: [
          {
            type: "mrkdwn",
            text: `*Environment:*\n${environment}`
          },
          {
            type: "mrkdwn",
            text: `*Email:*\n$${event.user.email}`
          },
          {
            type: "mrkdwn",
            text: `*Auth0 User ID:*\n$${event.user.user_id}`
          },
          {
            type: "mrkdwn",
            text: `*Reason:*\n$${reason}`
          }
        ]
      },
      {
        type: "section",
        text: {
          type: "mrkdwn",
          text: `*Error Details:*\n\`\`\`$${errorDetails || 'No details available'}\`\`\``
        }
      },
      {
        type: "context",
        elements: [
          {
            type: "mrkdwn",
            text: `Timestamp: $${new Date().toISOString()}`
          }
        ]
      }
    ]
  };

  try {
    await axios.post(event.secrets.SLACK_WEBHOOK_URL, message, {
      headers: { 'Content-Type': 'application/json' },
      timeout: 5000
    });
    console.log('[${environment}] Slack notification sent for failed registration');
  } catch (slackError) {
    // Don't let Slack failure affect the main flow
    console.error('[${environment}] Failed to send Slack notification:', slackError.message);
  }
}
