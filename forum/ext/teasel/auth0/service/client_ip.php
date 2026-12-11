<?php
namespace teasel\auth0\service;

/**
 * Works out the visitor's real IP address.
 *
 * Requests reach phpBB through Cloudflare and then the AWS load balancer, so
 * REMOTE_ADDR is the private address of whichever load-balancer node carried
 * the request. That address changes between requests, which made phpBB's
 * session IP check log members out at random, and it made IP bans, login
 * limits and moderators' poster IPs meaningless.
 *
 * Cloudflare sends the visitor's address in CF-Connecting-IP and the load
 * balancer only accepts connections from Cloudflare's ranges, so the header is
 * trusted only when the connection itself comes from a private address.
 */
class client_ip
{
    /**
     * @param string $remote_addr      REMOTE_ADDR as phpBB read it
     * @param string $cf_connecting_ip CF-Connecting-IP header, or ''
     * @return string The address phpBB should use
     */
    public static function resolve($remote_addr, $cf_connecting_ip)
    {
        $remote = trim((string) $remote_addr);
        if (!self::is_internal($remote)) {
            return (string) $remote_addr;
        }

        $visitor = trim((string) $cf_connecting_ip);
        if ($visitor !== '' && filter_var($visitor, FILTER_VALIDATE_IP) !== false) {
            return $visitor;
        }

        return (string) $remote_addr;
    }

    /**
     * Private (RFC 1918 / RFC 4193) or loopback address.
     */
    public static function is_internal($ip)
    {
        if (filter_var($ip, FILTER_VALIDATE_IP) === false) {
            return false;
        }

        if ($ip === '::1' || strpos($ip, '127.') === 0) {
            return true;
        }

        return filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_NO_PRIV_RANGE) === false;
    }
}
