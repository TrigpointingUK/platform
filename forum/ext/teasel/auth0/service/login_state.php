<?php
namespace teasel\auth0\service;

/**
 * Values that carry an Auth0 sign-in from the forum to Auth0 and back.
 *
 * No phpBB dependencies, so it can be unit-tested on its own.
 */
class login_state
{
    /** How long an admin re-authentication may take, in seconds */
    const REAUTH_TTL = 600;

    /** Most characters of a post-login redirect target we will keep */
    const MAX_REDIRECT_LENGTH = 1000;

    /**
     * OAuth `state` for an ordinary sign-in: 256 random bits.
     */
    public static function generate()
    {
        return bin2hex(random_bytes(32));
    }

    /**
     * OAuth `state` for an admin re-authentication.
     *
     * Records whose re-authentication it is and when it started. The value is
     * also stored against the phpBB session, so it cannot be forged; it is
     * readable in the URL, which is fine.
     */
    public static function generate_reauth($user_id, $now)
    {
        return 'r.' . (int) $user_id . '.' . (int) $now . '.' . bin2hex(random_bytes(24));
    }

    /**
     * @return array|null [user_id, started_at] for a re-authentication state, otherwise null
     */
    public static function parse_reauth($state)
    {
        if (is_string($state) && preg_match('/^r\.([1-9][0-9]{0,9})\.([0-9]{1,12})\.[0-9a-f]{48}$/', $state, $m)) {
            return [(int) $m[1], (int) $m[2]];
        }

        return null;
    }

    /**
     * PKCE code verifier derived from the state with a server-side secret.
     *
     * The browser only ever sees the S256 challenge, so a code intercepted
     * from another session's callback cannot be redeemed. Deriving the
     * verifier means it needs no storage of its own.
     */
    public static function code_verifier($state, $secret)
    {
        if (!is_string($secret) || $secret === '') {
            throw new \UnexpectedValueException('PKCE needs the client secret');
        }

        return id_token::base64url_encode(hash_hmac('sha256', 'pkce|' . $state, $secret, true));
    }

    public static function code_challenge($verifier)
    {
        return id_token::base64url_encode(hash('sha256', $verifier, true));
    }

    /**
     * A local page to return to after signing in, or '' when unsafe.
     *
     * Only forum scripts in the board root (and app.php routes) qualify;
     * anything with a scheme, host, parent path or the ACP is refused.
     * Any sid parameter is dropped because phpBB adds the new one.
     */
    public static function sanitise_redirect($redirect)
    {
        if (!is_string($redirect)) {
            return '';
        }

        $target = trim(str_replace('&amp;', '&', $redirect));
        if ($target === '' || strlen($target) > self::MAX_REDIRECT_LENGTH || preg_match('/[\x00-\x20\x7f\\\\<>"\']/', $target)) {
            return '';
        }

        $target = preg_replace('#^(?:\./|/)#', '', $target);

        if (!preg_match('#^(?:[a-z0-9_]+\.php|app\.php/[A-Za-z0-9_/-]*)(?:\?([^\#]*))?(?:\#[A-Za-z0-9_-]*)?$#', $target, $m)) {
            return '';
        }
        if (strpos($target, '..') !== false || strpos($target, '//') !== false) {
            return '';
        }

        if (isset($m[1]) && $m[1] !== '') {
            $kept = array_filter(explode('&', $m[1]), function ($pair) {
                return $pair !== '' && strpos($pair, 'sid=') !== 0;
            });
            $path = substr($target, 0, strpos($target, '?'));
            $fragment = (strpos($target, '#') !== false) ? substr($target, strpos($target, '#')) : '';
            $target = $path . ($kept ? '?' . implode('&', $kept) : '') . $fragment;
        }

        return $target;
    }
}
