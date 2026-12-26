<?php
namespace teasel\auth0\service;

use phpbb\auth\provider\oauth\service\exception;
use phpbb\config\config;
use phpbb\db\driver\driver_interface;
use phpbb\user;

/**
 * Finds the forum account for an Auth0 identity, and links or creates one on
 * the identity's first sign-in.
 */
class user_resolver
{
    /** MySQL named lock that serialises first sign-ins */
    const LOCK_NAME = 'teasel_auth0_link';

    /** @var driver_interface */
    protected $db;

    /** @var config */
    protected $config;

    /** @var user */
    protected $user;

    /** @var string */
    protected $root_path;

    /** @var string */
    protected $php_ext;

    /** @var string */
    protected $users_table;

    /** @var string */
    protected $groups_table;

    /** @var string */
    protected $oauth_accounts_table;

    public function __construct(driver_interface $db, config $config, user $user, $root_path, $php_ext, $users_table, $groups_table, $oauth_accounts_table)
    {
        $this->db = $db;
        $this->config = $config;
        $this->user = $user;
        $this->root_path = $root_path;
        $this->php_ext = $php_ext;
        $this->users_table = $users_table;
        $this->groups_table = $groups_table;
        $this->oauth_accounts_table = $oauth_accounts_table;
    }

    /**
     * Forum user linked to this Auth0 subject, or 0.
     *
     * @throws exception When the subject is linked to more than one account
     */
    public function mapped_user_id($provider, $sub)
    {
        $sql = 'SELECT user_id
            FROM ' . $this->oauth_accounts_table . "
            WHERE provider = '" . $this->db->sql_escape($provider) . "'
                AND oauth_provider_id = '" . $this->db->sql_escape((string) $sub) . "'";
        $result = $this->db->sql_query_limit($sql, 2);
        $rows = $this->db->sql_fetchrowset($result);
        $this->db->sql_freeresult($result);

        if (count($rows) > 1) {
            error_log('[auth0] one Auth0 identity is linked to several forum accounts; refusing sign-in');
            throw new exception('AUTH0_ACCOUNT_CONFLICT');
        }

        return $rows ? (int) $rows[0]['user_id'] : 0;
    }

    /**
     * Whether this forum account signs in through Auth0.
     */
    public function is_linked($provider, $user_id)
    {
        $sql = 'SELECT user_id
            FROM ' . $this->oauth_accounts_table . "
            WHERE provider = '" . $this->db->sql_escape($provider) . "'
                AND user_id = " . (int) $user_id;
        $result = $this->db->sql_query_limit($sql, 1);
        $row = $this->db->sql_fetchrow($result);
        $this->db->sql_freeresult($result);

        return (bool) $row;
    }

    /**
     * @return array|null user_id, username and user_type, or null when there is no such user
     */
    public function load_user($user_id)
    {
        $sql = 'SELECT user_id, username, user_type
            FROM ' . $this->users_table . '
            WHERE user_id = ' . (int) $user_id;
        $result = $this->db->sql_query($sql);
        $row = $this->db->sql_fetchrow($result);
        $this->db->sql_freeresult($result);

        return $row ?: null;
    }

    /**
     * Link this new Auth0 identity to its forum account, creating one if needed.
     *
     * Linking goes by email address, so it happens only once Auth0 says the
     * address is verified. Founder accounts (the break-glass administrators)
     * and accounts already linked to another Auth0 identity are never taken.
     *
     * Whoever used an existing account before may not own the address, so
     * linking it also ends every session and replaces the forum password.
     *
     * @return int user_id
     * @throws exception With a language key the login page shows
     */
    public function link_or_create($provider, array $claims)
    {
        $this->lock();

        try {
            // A sign-in in another tab may have linked it while we waited
            $user_id = $this->mapped_user_id($provider, $claims['sub']);
            if ($user_id) {
                return $user_id;
            }

            $email = isset($claims['email']) && is_string($claims['email']) ? strtolower(trim($claims['email'])) : '';
            if ($email === '' || !id_token::email_verified($claims)) {
                throw new exception('AUTH0_EMAIL_NOT_VERIFIED');
            }

            $user_id = $this->existing_account_for_email($provider, $email);
            if ($user_id) {
                $this->end_earlier_access($user_id);
            } else {
                $user_id = $this->create_user($claims, $email);
            }

            $sql = 'INSERT INTO ' . $this->oauth_accounts_table . ' ' . $this->db->sql_build_array('INSERT', [
                'user_id'           => (int) $user_id,
                'provider'          => (string) $provider,
                'oauth_provider_id' => (string) $claims['sub'],
            ]);
            $this->db->sql_query($sql);

            error_log('[auth0] linked an Auth0 identity to forum user_id=' . (int) $user_id);

            return (int) $user_id;
        } finally {
            $this->unlock();
        }
    }

    /**
     * The unlinked, non-founder account holding this email, or 0 if there is none.
     *
     * The forum has some accounts that share an address. Then the one with
     * the most posts wins, then the most recent visit, then the oldest.
     *
     * @throws exception When every account with the address is a founder or already linked
     */
    protected function existing_account_for_email($provider, $email)
    {
        $sql = 'SELECT u.user_id, u.user_type, u.user_posts, u.user_lastvisit, o.user_id AS linked
            FROM ' . $this->users_table . ' u
            LEFT JOIN ' . $this->oauth_accounts_table . " o
                ON (o.user_id = u.user_id AND o.provider = '" . $this->db->sql_escape($provider) . "')
            WHERE LOWER(u.user_email) = '" . $this->db->sql_escape($email) . "'
                AND u.user_type <> " . USER_IGNORE;
        $result = $this->db->sql_query($sql);
        $rows = $this->db->sql_fetchrowset($result);
        $this->db->sql_freeresult($result);

        if (!$rows) {
            return 0;
        }

        $candidates = array_values(array_filter($rows, function ($row) {
            return (int) $row['user_type'] !== USER_FOUNDER && $row['linked'] === null;
        }));

        if (!$candidates) {
            foreach ($rows as $row) {
                if ((int) $row['user_type'] !== USER_FOUNDER) {
                    throw new exception('AUTH0_EMAIL_ALREADY_LINKED');
                }
            }
            error_log('[auth0] refused to link an Auth0 identity to founder account(s) by email');
            throw new exception('AUTH0_EMAIL_IS_FOUNDER');
        }

        usort($candidates, function ($a, $b) {
            return [(int) $b['user_posts'], (int) $b['user_lastvisit'], (int) $a['user_id']]
                <=> [(int) $a['user_posts'], (int) $a['user_lastvisit'], (int) $b['user_id']];
        });

        if (count($candidates) > 1) {
            error_log('[auth0] ' . count($candidates) . ' forum accounts share the signing-in email; chose user_id=' . (int) $candidates[0]['user_id']);
        }

        return (int) $candidates[0]['user_id'];
    }

    /**
     * Lock out whoever held the account before it was linked.
     */
    protected function end_earlier_access($user_id)
    {
        $sql = 'UPDATE ' . $this->users_table . '
            SET ' . $this->db->sql_build_array('UPDATE', [
                'user_password' => $this->unknown_password_hash(),
                'user_passchg'  => time(),
            ]) . '
            WHERE user_id = ' . (int) $user_id;
        $this->db->sql_query($sql);

        // Deletes every persistent-login key and session of the account
        $this->user->reset_login_keys((int) $user_id);
    }

    /**
     * Hash of a password nobody knows, for accounts that sign in only through Auth0.
     */
    protected function unknown_password_hash()
    {
        return phpbb_hash(bin2hex(random_bytes(32)));
    }

    /**
     * @return int user_id
     * @throws exception When phpBB cannot create the account
     */
    protected function create_user(array $claims, $email)
    {
        if (!function_exists('user_add')) {
            include_once($this->root_path . 'includes/functions_user.' . $this->php_ext);
        }

        $user_row = [
            'username'             => $this->unique_username($this->base_username($claims)),
            'user_password'        => $this->unknown_password_hash(),
            'user_email'           => $email,
            'group_id'             => $this->registered_group_id(),
            'user_type'            => USER_NORMAL,
            'user_actkey'          => '',
            'user_inactive_reason' => 0,
            'user_inactive_time'   => 0,
            // user_add() defaults this to 0; ucp_register sets it explicitly, so must we,
            // otherwise new members skip the Newly Registered Users group (post moderation)
            'user_new'             => ($this->config['new_member_post_limit']) ? 1 : 0,
        ];

        $user_id = user_add($user_row);
        if (!is_int($user_id) || $user_id <= 0) {
            error_log('[auth0] user_add failed for a new Auth0 member');
            throw new exception('AUTH0_LOGIN_FAILED');
        }

        error_log('[auth0] created forum user_id=' . $user_id . ' for a new Auth0 member');

        return $user_id;
    }

    /**
     * Auth0 nickname, else name, HTML-escaped as phpBB stores usernames (see
     * username::from_claims), else a random one.
     */
    protected function base_username(array $claims)
    {
        $name = username::from_claims($claims);

        return $name !== null ? $name : 'user_' . bin2hex(random_bytes(4));
    }

    protected function unique_username($base)
    {
        $username = $base;
        for ($counter = 1; $counter <= 100; $counter++) {
            $sql = 'SELECT user_id
                FROM ' . $this->users_table . "
                WHERE username_clean = '" . $this->db->sql_escape(utf8_clean_string($username)) . "'";
            $result = $this->db->sql_query_limit($sql, 1);
            $taken = (bool) $this->db->sql_fetchrow($result);
            $this->db->sql_freeresult($result);

            if (!$taken) {
                return $username;
            }

            $username = $base . $counter;
        }

        return 'user_' . bin2hex(random_bytes(4));
    }

    protected function registered_group_id()
    {
        $sql = 'SELECT group_id
            FROM ' . $this->groups_table . "
            WHERE group_name = 'REGISTERED'
                AND group_type = " . GROUP_SPECIAL;
        $result = $this->db->sql_query($sql);
        $group_id = (int) $this->db->sql_fetchfield('group_id');
        $this->db->sql_freeresult($result);

        return $group_id ?: 2;
    }

    protected function lock()
    {
        $result = $this->db->sql_query("SELECT GET_LOCK('" . self::LOCK_NAME . "', 10) AS got_lock");
        $got_lock = (int) $this->db->sql_fetchfield('got_lock');
        $this->db->sql_freeresult($result);

        if ($got_lock !== 1) {
            throw new exception('AUTH0_LOGIN_FAILED');
        }
    }

    protected function unlock()
    {
        $result = $this->db->sql_query("SELECT RELEASE_LOCK('" . self::LOCK_NAME . "') AS released");
        $this->db->sql_freeresult($result);
    }
}
