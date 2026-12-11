<?php
namespace teasel\auth0\service;

/**
 * Reads the OpenID Connect ID token that Auth0's token endpoint returns.
 *
 * No phpBB dependencies, so it can be unit-tested on its own.
 */
class id_token
{
    /** Clock skew allowed between us and Auth0, in seconds */
    const LEEWAY = 120;

    /**
     * Decode the token's claims and check Auth0 issued it to us.
     *
     * The token arrives straight from Auth0's token endpoint over verified TLS,
     * in exchange for our client secret, so its signature need not be checked
     * (OpenID Connect Core 1.0, section 3.1.3.7, step 6). Issuer, audience and
     * lifetime still are.
     *
     * @param mixed  $jwt      Compact JWT from the token response
     * @param string $issuer   Expected issuer, e.g. https://auth.example.com/
     * @param string $audience Our client ID
     * @param int    $now      Current Unix time
     * @return array Claims
     * @throws \UnexpectedValueException When the token is missing, malformed or not for us
     */
    public static function claims($jwt, $issuer, $audience, $now)
    {
        if (!is_string($jwt) || $jwt === '') {
            throw new \UnexpectedValueException('no ID token in the token response');
        }

        $parts = explode('.', $jwt);
        if (count($parts) !== 3) {
            throw new \UnexpectedValueException('ID token is not a compact JWT');
        }

        $json = self::base64url_decode($parts[1]);
        $claims = ($json === false) ? null : json_decode($json, true);
        if (!is_array($claims)) {
            throw new \UnexpectedValueException('ID token payload is not a JSON object');
        }

        if ($issuer === '' || ($claims['iss'] ?? null) !== $issuer) {
            throw new \UnexpectedValueException('ID token issuer does not match');
        }

        $aud = $claims['aud'] ?? null;
        $audiences = is_array($aud) ? $aud : [$aud];
        if ($audience === '' || !in_array($audience, $audiences, true)) {
            throw new \UnexpectedValueException('ID token audience does not match');
        }
        if (count($audiences) > 1 && ($claims['azp'] ?? null) !== $audience) {
            throw new \UnexpectedValueException('ID token authorised party does not match');
        }

        $exp = self::int_claim($claims, 'exp');
        if ($exp === null || $exp + self::LEEWAY < $now) {
            throw new \UnexpectedValueException('ID token has expired');
        }

        $iat = self::int_claim($claims, 'iat');
        if (array_key_exists('iat', $claims) && ($iat === null || $iat - self::LEEWAY > $now)) {
            throw new \UnexpectedValueException('ID token was issued in the future');
        }

        if (!isset($claims['sub']) || !is_string($claims['sub']) || $claims['sub'] === '') {
            throw new \UnexpectedValueException('ID token has no subject');
        }

        return $claims;
    }

    /**
     * True only when Auth0 asserts the email address is verified.
     *
     * Anyone can sign up to Auth0 with someone else's address and sign in
     * before verifying it, so an unverified address proves nothing.
     */
    public static function email_verified(array $claims)
    {
        return isset($claims['email_verified']) && $claims['email_verified'] === true;
    }

    /**
     * Role names from the namespaced roles claim set by our post-login Action.
     *
     * @return string[] Empty when the claim is missing or malformed
     */
    public static function roles(array $claims, $claim_name)
    {
        if (!isset($claims[$claim_name]) || !is_array($claims[$claim_name])) {
            return [];
        }

        return array_values(array_filter($claims[$claim_name], 'is_string'));
    }

    /**
     * Whether the user entered their credentials at or after $since.
     *
     * Auth0 includes auth_time when the authorisation request carries max_age.
     */
    public static function authenticated_since(array $claims, $since, $now)
    {
        $auth_time = self::int_claim($claims, 'auth_time');

        return $auth_time !== null
            && $auth_time >= $since - self::LEEWAY
            && $auth_time <= $now + self::LEEWAY;
    }

    /**
     * @return string|false
     */
    public static function base64url_decode($data)
    {
        if (!is_string($data) || preg_match('/[^A-Za-z0-9_-]/', $data)) {
            return false;
        }

        $padded = strtr($data, '-_', '+/');
        $remainder = strlen($padded) % 4;
        if ($remainder) {
            $padded .= str_repeat('=', 4 - $remainder);
        }

        return base64_decode($padded, true);
    }

    public static function base64url_encode($data)
    {
        return rtrim(strtr(base64_encode($data), '+/', '-_'), '=');
    }

    /**
     * Numeric claim as an integer, or null when absent or not a number.
     */
    protected static function int_claim(array $claims, $name)
    {
        if (!isset($claims[$name]) || !(is_int($claims[$name]) || is_float($claims[$name]))) {
            return null;
        }

        return (int) $claims[$name];
    }
}
