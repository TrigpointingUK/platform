<?php
/**
 * Auth0 sign-in for the TrigpointingUK forum
 *
 * @copyright (c) 2024 Teasel
 * @license http://opensource.org/licenses/gpl-2.0.php GNU General Public License v2
 */

if (!defined('IN_PHPBB'))
{
    exit;
}

if (empty($lang) || !is_array($lang))
{
    $lang = [];
}

$lang = array_merge($lang, [
    // Label of phpBB's own OAuth button on the login page
    'AUTH_PROVIDER_OAUTH_SERVICE_AUTH0' => 'Sign in with your TrigpointingUK account',

    'AUTH0_PASSWORD_FORM_EXPLAIN' => 'Emergency sign-in for forum founder accounts only',
    'AUTH0_PASSWORD_LOGIN_FOUNDERS_ONLY' => 'The username and password form is only for emergency administrator accounts. Please use the “Sign in with your TrigpointingUK account” button instead.',

    'AUTH0_EMAIL_NOT_VERIFIED' => 'Please verify your email address before signing in to the forum. Check your inbox for the verification email from TrigpointingUK, then try again.',
    'AUTH0_EMAIL_ALREADY_LINKED' => 'Your email address already belongs to a forum account that signs in with a different TrigpointingUK login. Please sign in the way you did before, or contact the forum administrators to have the two linked.',
    'AUTH0_EMAIL_IS_FOUNDER' => 'Your email address belongs to a forum administrator account, which cannot be linked automatically. Please contact the forum administrators.',
    'AUTH0_ACCOUNT_INACTIVE' => 'Your forum account has been deactivated. Please contact the forum administrators if you think this is a mistake.',
    'AUTH0_ACCOUNT_CONFLICT' => 'There is a problem with the forum account linked to your TrigpointingUK login. Please contact the forum administrators.',

    'AUTH0_STATE_INVALID' => 'Your sign-in expired or was started in another tab. Please try again.',
    'AUTH0_LOGIN_CANCELLED' => 'Signing in with your TrigpointingUK account did not complete. Please try again.',
    'AUTH0_LOGIN_FAILED' => 'Sorry, signing in did not work. Please try again in a moment.',
    'AUTH0_LINKING_DISABLED' => 'Linking other accounts is not available on this forum: you sign in with your TrigpointingUK account.',
    'AUTH0_PAGE_CLOSED' => 'This page is not available: you sign in to the forum with your TrigpointingUK account.',
    'AUTH0_EMAIL_CHANGE_CLOSED' => 'You cannot change your forum email address here, because it is used to match your TrigpointingUK account. Please contact the forum administrators.',
    'AUTH0_REAUTH_FAILED' => 'The administration control panel needs you to confirm your identity again, and that did not work. Please sign in again and retry.',

    // Unsent post backup (overall_header_head_append.html)
    'AUTH0_DRAFT_RESTORED' => 'We have put back text you had not sent yet, saved %s.',
    'AUTH0_DRAFT_DISCARD' => 'Discard it',
]);
