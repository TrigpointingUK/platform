<?php
/**
 * Seeds a fresh board with the live forum's security settings and a cast of
 * accounts covering each sign-in case. Prints the user ids as JSON.
 */
require __DIR__ . '/cli_bootstrap.php';

const PROVIDER = 'auth.provider.oauth.service.auth0';

// The live board's settings on 2026-12-11, apart from the host name
$settings = [
    'auth_method'           => 'oauth',
    'cookie_domain'         => 'forum.test',
    'cookie_name'           => 'phpbb_e2e',
    'cookie_path'           => '/',
    'cookie_secure'         => 1,
    'server_name'           => 'forum.test',
    'server_protocol'       => 'https://',
    'server_port'           => 443,
    'script_path'           => '/',
    'force_server_vars'     => 0,
    'ip_check'              => 4,
    'browser_check'         => 1,
    'referer_validation'    => 1,
    'forwarded_for_check'   => 0,
    'session_length'        => 3600,
    'allow_autologin'       => 0,
    'max_autologin_time'    => 1,
    'new_member_post_limit' => 1,
    'require_activation'    => 3,
    'allow_password_reset'  => 0,
    'max_login_attempts'    => 3,
    'ip_login_limit_max'    => 50,
    'ip_login_limit_time'   => 21600,
    'form_token_lifetime'   => 7200,
    'email_enable'          => 0,
];
foreach ($settings as $name => $value) {
    $config->set($name, $value);
}

function group_id($name)
{
    global $db;
    $result = $db->sql_query("SELECT group_id FROM " . GROUPS_TABLE . " WHERE group_name = '" . $db->sql_escape($name) . "'");
    $id = (int) $db->sql_fetchfield('group_id');
    $db->sql_freeresult($result);
    return $id;
}

function make_user($username, $password, $email, $posts = 0)
{
    global $db;
    $user_id = user_add([
        'username'      => $username,
        'user_password' => phpbb_hash($password),
        'user_email'    => $email,
        'group_id'      => group_id('REGISTERED'),
        'user_type'     => USER_NORMAL,
    ]);
    if ($posts) {
        $db->sql_query('UPDATE ' . USERS_TABLE . ' SET user_posts = ' . (int) $posts . ' WHERE user_id = ' . (int) $user_id);
    }
    return (int) $user_id;
}

function make_founder($user_id)
{
    global $db;
    $db->sql_query('UPDATE ' . USERS_TABLE . ' SET user_type = ' . USER_FOUNDER . ' WHERE user_id = ' . (int) $user_id);
    group_user_add(group_id('ADMINISTRATORS'), [$user_id], false, false, true);
}

function link_auth0($user_id, $sub)
{
    global $db, $table_prefix;
    $db->sql_query('INSERT INTO ' . $table_prefix . 'oauth_accounts ' . $db->sql_build_array('INSERT', [
        'user_id'           => (int) $user_id,
        'provider'          => PROVIDER,
        'oauth_provider_id' => $sub,
    ]));
}

$result = $db->sql_query("SELECT user_id FROM " . USERS_TABLE . " WHERE username_clean = 'teaseladmin'");
$ids = ['TeaselAdmin' => (int) $db->sql_fetchfield('user_id')];
$db->sql_freeresult($result);

$admins = group_id('ADMINISTRATORS');

$ids['TrigpointingUK'] = make_user('TrigpointingUK', 'Founder2-pass-1', 'founder2@example.org');
make_founder($ids['TrigpointingUK']);
link_auth0($ids['TrigpointingUK'], 'auth0|founder2');

$ids['Teasel'] = make_user('Teasel', 'Teasel-legacy-1', 'teasel@example.org', 120);
group_user_add($admins, [$ids['Teasel']]);
link_auth0($ids['Teasel'], 'auth0|teasel');

$ids['agentmancuso'] = make_user('agentmancuso', 'Agent-legacy-1', 'agent@example.org', 40);
group_user_add($admins, [$ids['agentmancuso']]);
link_auth0($ids['agentmancuso'], 'auth0|agent');

$ids['alice'] = make_user('alice', 'Alice-legacy-1', 'alice@example.org', 3);
link_auth0($ids['alice'], 'auth0|alice');

$ids['bob'] = make_user('bob', 'Bob-legacy-1', 'bob@example.org', 5);

// Never linked, like most of the live board's older accounts
$ids['dave'] = make_user('dave', 'Dave-legacy-1', 'dave@example.org', 7);
$ids['frank'] = make_user('frank', 'Frank-legacy-1', 'frank@example.org', 9);

// Linked, and still knows the old forum password, which the UCP asks for
$ids['erin'] = make_user('erin', 'Erin-legacy-1', 'erin@example.org', 4);
link_auth0($ids['erin'], 'auth0|erin');

$ids['carol'] = make_user('carol', 'Carol-legacy-1', 'carol@example.org', 1);
link_auth0($ids['carol'], 'auth0|carol');
user_active_flip('deactivate', [$ids['carol']], INACTIVE_MANUAL);

$ids['dup_small'] = make_user('dup_small', 'Dup-legacy-1', 'dup@example.org', 2);
$ids['dup_big'] = make_user('dup_big', 'Dup-legacy-2', 'dup@example.org', 10);

echo json_encode($ids), "\n";
