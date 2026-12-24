<?php
/**
 * Unit tests for the teasel/auth0 helpers that do not need phpBB.
 *
 * Usage: php forum/tests/unit/run.php
 * (make forum-test runs it in the PHP 8.2 image the forum uses)
 */

use teasel\auth0\service\client_ip;
use teasel\auth0\service\group_sync;
use teasel\auth0\service\id_token;
use teasel\auth0\service\login_state;
use teasel\auth0\service\username;

$service_dir = __DIR__ . '/../../ext/teasel/auth0/service/';
foreach (['id_token', 'client_ip', 'login_state', 'group_sync', 'username'] as $class) {
    require $service_dir . $class . '.php';
}

$failures = 0;
$count = 0;

function test($name, callable $body)
{
    global $failures, $count;
    $count++;
    try {
        $body();
        echo "PASS $name\n";
    } catch (Throwable $e) {
        $failures++;
        echo "FAIL $name: " . $e->getMessage() . "\n";
    }
}

function same($expected, $actual, $what = '')
{
    if ($expected !== $actual) {
        throw new Exception(trim("$what expected " . var_export($expected, true) . ', got ' . var_export($actual, true)));
    }
}

function throws(callable $body, $what)
{
    try {
        $body();
    } catch (UnexpectedValueException $e) {
        return;
    }
    throw new Exception("$what: no exception");
}

const ISS = 'https://auth.example.com/';
const AUD = 'client-123';
const NOW = 1800000000;

function jwt(array $claims)
{
    return id_token::base64url_encode('{"alg":"RS256"}') . '.'
        . id_token::base64url_encode(json_encode($claims)) . '.sig';
}

function claims(array $overrides = [])
{
    return array_merge(['iss' => ISS, 'aud' => AUD, 'sub' => 'auth0|1', 'exp' => NOW + 600, 'iat' => NOW], $overrides);
}

// --- id_token ---------------------------------------------------------------

test('id_token accepts a token issued to us', function () {
    same('auth0|1', id_token::claims(jwt(claims()), ISS, AUD, NOW)['sub']);
});

test('id_token accepts an audience list naming us as authorised party', function () {
    $token = jwt(claims(['aud' => [AUD, 'https://api.example.com'], 'azp' => AUD]));
    same('auth0|1', id_token::claims($token, ISS, AUD, NOW)['sub']);
});

test('id_token refuses the wrong issuer, audience or authorised party', function () {
    throws(function () { id_token::claims(jwt(claims(['iss' => 'https://evil.example/'])), ISS, AUD, NOW); }, 'issuer');
    throws(function () { id_token::claims(jwt(claims(['aud' => 'other'])), ISS, AUD, NOW); }, 'audience');
    throws(function () { id_token::claims(jwt(claims(['aud' => [AUD, 'x']])), ISS, AUD, NOW); }, 'azp missing');
    throws(function () { id_token::claims(jwt(claims()), '', AUD, NOW); }, 'empty issuer');
    throws(function () { id_token::claims(jwt(claims(['aud' => ''])), ISS, '', NOW); }, 'empty audience');
});

test('id_token enforces lifetime with leeway', function () {
    same('auth0|1', id_token::claims(jwt(claims(['exp' => NOW - 60])), ISS, AUD, NOW)['sub']);
    throws(function () { id_token::claims(jwt(claims(['exp' => NOW - 600])), ISS, AUD, NOW); }, 'expired');
    throws(function () { id_token::claims(jwt(claims(['exp' => null])), ISS, AUD, NOW); }, 'no exp');
    throws(function () { id_token::claims(jwt(claims(['iat' => NOW + 600])), ISS, AUD, NOW); }, 'future iat');
    throws(function () { id_token::claims(jwt(claims(['exp' => 'soon'])), ISS, AUD, NOW); }, 'string exp');
});

test('id_token refuses malformed tokens and a missing subject', function () {
    foreach ([null, '', 'a.b', 'a.b.c.d', 'x.@@@.y', 'x.' . id_token::base64url_encode('[1]') . '.y'] as $bad) {
        throws(function () use ($bad) { id_token::claims($bad, ISS, AUD, NOW); }, var_export($bad, true));
    }
    throws(function () { id_token::claims(jwt(claims(['sub' => ''])), ISS, AUD, NOW); }, 'empty sub');
    throws(function () { id_token::claims(jwt(claims(['sub' => 42])), ISS, AUD, NOW); }, 'numeric sub');
});

test('email_verified is true only for JSON true', function () {
    same(true, id_token::email_verified(['email_verified' => true]));
    foreach ([false, 'true', 1, null] as $value) {
        same(false, id_token::email_verified(['email_verified' => $value]), var_export($value, true));
    }
    same(false, id_token::email_verified([]));
});

test('roles keeps only strings from the named claim', function () {
    $claim = 'https://trigpointing.uk/roles';
    same(['forum-admin', 'api-admin'], id_token::roles([$claim => ['forum-admin', 7, null, 'api-admin']], $claim));
    same([], id_token::roles([$claim => 'forum-admin'], $claim));
    same([], id_token::roles([], $claim));
});

test('authenticated_since needs a recent auth_time', function () {
    same(true, id_token::authenticated_since(['auth_time' => NOW], NOW - 5, NOW));
    same(true, id_token::authenticated_since(['auth_time' => NOW - 60], NOW, NOW));
    same(false, id_token::authenticated_since(['auth_time' => NOW - 3600], NOW - 10, NOW));
    same(false, id_token::authenticated_since(['auth_time' => NOW + 3600], NOW, NOW));
    same(false, id_token::authenticated_since([], NOW, NOW));
});

// --- client_ip --------------------------------------------------------------

test('client_ip trusts CF-Connecting-IP only from internal addresses', function () {
    same('203.0.113.9', client_ip::resolve('10.0.1.23', '203.0.113.9'), 'from the ALB');
    same('2001:db8::7', client_ip::resolve('10.0.0.5', '2001:db8::7'), 'IPv6 visitor');
    same('203.0.113.9', client_ip::resolve('127.0.0.1', '203.0.113.9'), 'loopback');
    same('203.0.113.9', client_ip::resolve('fd00::1', '203.0.113.9'), 'IPv6 private');
    same('198.51.100.1', client_ip::resolve('198.51.100.1', '203.0.113.9'), 'direct from the internet');
    same('10.0.1.23', client_ip::resolve('10.0.1.23', ''), 'no header');
    same('10.0.1.23', client_ip::resolve('10.0.1.23', 'not-an-ip'), 'junk header');
    same('10.0.1.23', client_ip::resolve('10.0.1.23', '1.2.3.4, 5.6.7.8'), 'list in header');
});

// --- login_state ------------------------------------------------------------

test('states are long random hex', function () {
    $a = login_state::generate();
    same(1, preg_match('/^[0-9a-f]{64}$/', $a));
    same(false, $a === login_state::generate(), 'two states equal');
    same(null, login_state::parse_reauth($a), 'ordinary state parsed as re-auth');
});

test('re-authentication states round-trip and refuse tampering', function () {
    $state = login_state::generate_reauth(59, NOW);
    same([59, NOW], login_state::parse_reauth($state));
    same(null, login_state::parse_reauth(substr($state, 0, -1)), 'truncated');
    same(null, login_state::parse_reauth('r.0.' . NOW . '.' . str_repeat('a', 48)), 'user 0');
    same(null, login_state::parse_reauth('r.59.' . NOW . '.' . str_repeat('A', 48)), 'upper-case');
    same(null, login_state::parse_reauth(['r.59']), 'array');
});

test('PKCE follows RFC 7636 and depends on state and secret', function () {
    same('E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM',
        login_state::code_challenge('dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk'), 'RFC 7636 appendix B');
    $verifier = login_state::code_verifier('state-1', 'secret');
    same(1, preg_match('/^[A-Za-z0-9_-]{43}$/', $verifier), 'verifier format');
    same($verifier, login_state::code_verifier('state-1', 'secret'), 'not deterministic');
    same(false, $verifier === login_state::code_verifier('state-2', 'secret'), 'ignores state');
    same(false, $verifier === login_state::code_verifier('state-1', 'other'), 'ignores secret');
    throws(function () { login_state::code_verifier('state-1', ''); }, 'empty secret');
});

test('return targets keep local forum pages only', function () {
    $keep = [
        'viewtopic.php?t=1'                    => 'viewtopic.php?t=1',
        './viewtopic.php?f=4&amp;t=1'          => 'viewtopic.php?f=4&t=1',
        '/viewtopic.php?p=9#p9'                => 'viewtopic.php?p=9#p9',
        'posting.php?mode=reply&t=5&sid=abc12' => 'posting.php?mode=reply&t=5',
        'viewforum.php?sid=abc&f=2'            => 'viewforum.php?f=2',
        'memberlist.php?mode=viewprofile&u=48' => 'memberlist.php?mode=viewprofile&u=48',
        'app.php/thankslist'                   => 'app.php/thankslist',
        'index.php'                            => 'index.php',
    ];
    foreach ($keep as $in => $out) {
        same($out, login_state::sanitise_redirect($in), $in);
    }
    $refuse = ['', 'https://evil.example/', '//evil.example/x', '/\\evil.example', 'javascript:alert(1)',
        'adm/index.php', './adm/index.php', '../etc/passwd', 'viewtopic.php?t=1 x', 'view"topic.php',
        'sub/dir.php', 'viewtopic.php?u=//evil', str_repeat('a', 1000) . '.php', null, ['x']];
    foreach ($refuse as $in) {
        same('', login_state::sanitise_redirect($in), var_export($in, true));
    }
});

// --- group_sync -------------------------------------------------------------

test('roles add and remove the administrators group', function () {
    same(['add' => ['ADMINISTRATORS'], 'remove' => []], group_sync::plan(['forum-admin'], []));
    same(['add' => ['ADMINISTRATORS'], 'remove' => []], group_sync::plan(['api-admin', 'forum-admin'], []));
    same(['add' => [], 'remove' => ['ADMINISTRATORS']], group_sync::plan([], ['ADMINISTRATORS']));
    same(['add' => [], 'remove' => ['ADMINISTRATORS']], group_sync::plan(['wiki-admin'], ['ADMINISTRATORS']));
    same(['add' => [], 'remove' => []], group_sync::plan(['api-admin'], ['ADMINISTRATORS']));
    same(['add' => [], 'remove' => []], group_sync::plan([], []));
});

test('one role is enough when several map to the same group', function () {
    // The old code removed the group again for the second, absent role
    same(['add' => [], 'remove' => []], group_sync::plan(['forum-admin'], ['ADMINISTRATORS']));
});

test('groups outside the map are never touched', function () {
    $map = ['forum-mod' => 'GLOBAL_MODERATORS'];
    same(['add' => [], 'remove' => []], group_sync::plan([], ['ADMINISTRATORS'], $map));
    same(['add' => ['GLOBAL_MODERATORS'], 'remove' => []], group_sync::plan(['forum-mod'], ['ADMINISTRATORS'], $map));
});

// --- username ---------------------------------------------------------------

test('usernames are stored HTML-escaped as phpBB stores them', function () {
    same('&lt;svg/onload=import(\'//x.y\')&gt;', username::from_claims(['nickname' => "<svg/onload=import('//x.y')>"]));
    same('Nick &amp; Ali', username::from_claims(['nickname' => 'Nick & Ali']));
    same('Duncan &quot;McC&quot;', username::from_claims(['nickname' => 'Duncan "McC"']));
    same("O'Brien", username::from_claims(['nickname' => "O'Brien"]));
});

test('usernames fall back from nickname to name and never use an email', function () {
    same('Bob', username::from_claims(['nickname' => '', 'name' => 'Bob']));
    same(null, username::from_claims(['nickname' => 'bob@example.org', 'name' => 'bob@example.org']));
    same(null, username::from_claims(['nickname' => " \t ", 'name' => 42]));
    same(null, username::from_claims([]));
});

test('usernames lose control and invisible characters and extra space', function () {
    same('Steve Hawley', username::from_claims(['nickname' => "  Steve \n\x01 Hawley\u{200B} "]));
    same(null, username::from_claims(['nickname' => "\u{200B}\u{202E}"]));
    same(null, username::from_claims(['nickname' => "bad \xC3\x28 utf8"]));
});

test('long usernames are cut before escaping and fit phpBB', function () {
    same(username::MAX_CHARS, mb_strlen(username::from_claims(['nickname' => str_repeat('é', 100)])));
    $quotes = username::from_claims(['nickname' => str_repeat('"', 100)]);
    same(str_repeat('&quot;', username::MAX_CHARS), $quotes);
    same(true, mb_strlen($quotes) <= 255, 'escaped length');
});

echo "\n" . ($count - $failures) . " passed, $failures failed\n";
exit($failures ? 1 : 0);
