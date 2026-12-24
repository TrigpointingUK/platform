<?php
namespace teasel\auth0\service;

/**
 * Builds the forum username for a member's first Auth0 sign-in.
 *
 * phpBB stores usernames already HTML-escaped: its request layer runs every
 * input through htmlspecialchars(ENT_COMPAT), and the templates print the
 * stored username as it is. This name comes from an ID-token claim, not the
 * request layer, so it must be escaped here in the same way. Otherwise a
 * nickname such as <svg onload=…> becomes stored script on every forum page
 * that shows the member's name, including the ACP.
 *
 * Kept free of phpBB functions so forum/tests/unit can test it.
 */
class username
{
    /**
     * Longest raw name kept. Even if every character escapes to &quot;
     * (six characters), the stored name fits phpBB's 255-character column.
     */
    const MAX_CHARS = 40;

    /**
     * The Auth0 nickname, else the name, escaped as phpBB stores usernames,
     * or null when neither gives a usable name. Never the email address,
     * which Auth0 uses as the default name and which must not become public.
     *
     * @return string|null
     */
    public static function from_claims(array $claims)
    {
        foreach (['nickname', 'name'] as $claim) {
            if (!isset($claims[$claim]) || !is_string($claims[$claim]) || !mb_check_encoding($claims[$claim], 'UTF-8')) {
                continue;
            }

            // Drop invisible formatting and unassigned characters, then turn
            // runs of whitespace and control characters into one space
            $candidate = preg_replace('/[\p{Cf}\p{Co}\p{Cn}]/u', '', $claims[$claim]);
            $candidate = trim(preg_replace('/[\s\p{Cc}]+/u', ' ', $candidate));
            if (class_exists('Normalizer')) {
                $candidate = \Normalizer::normalize($candidate, \Normalizer::FORM_C);
            }

            if ($candidate === '' || strpos($candidate, '@') !== false) {
                continue;
            }

            $candidate = rtrim(mb_substr($candidate, 0, self::MAX_CHARS, 'UTF-8'));

            return htmlspecialchars($candidate, ENT_COMPAT, 'UTF-8');
        }

        return null;
    }
}
