<?php
namespace teasel\auth0\service;

use OAuth\Common\Consumer\Credentials;
use OAuth\ServiceFactory;
use phpbb\auth\provider\oauth\service\base;
use phpbb\auth\provider\oauth\service\exception;
use phpbb\auth\provider\oauth\token_storage;
use phpbb\db\driver\driver_interface;
use phpbb\log\log_interface;
use phpbb\request\request_interface;
use phpbb\user;

/**
 * Auth0 sign-in for phpBB's OAuth authentication provider.
 *
 * phpBB's OAuth provider sends the visitor to Auth0 and, on the way back,
 * calls perform_auth_login(). That checks the state, exchanges the code,
 * validates the ID token, finds or creates the forum account, refuses
 * deactivated accounts and syncs the Auth0 roles to forum groups. It then
 * returns the Auth0 subject and phpBB finishes the sign-in itself: ban check,
 * session, redirect. The event subscriber makes that session persistent, or
 * an admin session after an ACP re-authentication.
 *
 * Settings come from the environment:
 *   AUTH0_DOMAIN         custom domain of the Auth0 tenant
 *   AUTH0_CLIENT_ID      the forum application in Auth0
 *   AUTH0_CLIENT_SECRET
 *   AUTH0_GROUPS_CLAIM   ID token claim holding the roles
 */
class provider extends base
{
    const NAME = auth0::SERVICE_NAME;

    const SCOPES = ['openid', 'email', 'profile'];

    const DEFAULT_ROLES_CLAIM = 'https://trigpointing.uk/roles';

    /** @var request_interface */
    protected $request;

    /** @var user */
    protected $user;

    /** @var driver_interface */
    protected $db;

    /** @var log_interface */
    protected $log;

    /** @var user_resolver */
    protected $resolver;

    /** @var group_sync */
    protected $groups;

    /** @var string */
    protected $oauth_tokens_table;

    /** @var string */
    protected $oauth_states_table;

    /** @var string */
    protected $sessions_table;

    /** @var int Forum user this request signed in through Auth0, or 0 */
    protected $signed_in_user_id = 0;

    /** @var int Forum user this request re-authenticated for the ACP, or 0 */
    protected $reauth_user_id = 0;

    public function __construct(
        request_interface $request,
        user $user,
        driver_interface $db,
        log_interface $log,
        user_resolver $resolver,
        group_sync $groups,
        $oauth_tokens_table,
        $oauth_states_table,
        $sessions_table
    ) {
        $this->request = $request;
        $this->user = $user;
        $this->db = $db;
        $this->log = $log;
        $this->resolver = $resolver;
        $this->groups = $groups;
        $this->oauth_tokens_table = $oauth_tokens_table;
        $this->oauth_states_table = $oauth_states_table;
        $this->sessions_table = $sessions_table;
    }

    public function get_service_credentials()
    {
        return [
            'key'    => (string) getenv('AUTH0_CLIENT_ID'),
            'secret' => (string) getenv('AUTH0_CLIENT_SECRET'),
        ];
    }

    public function get_auth_scope()
    {
        return self::SCOPES;
    }

    public function get_external_service_class()
    {
        return '\\teasel\\auth0\\service\\auth0';
    }

    /**
     * Forum user this request signed in through Auth0, or 0.
     */
    public function get_signed_in_user_id()
    {
        return $this->signed_in_user_id;
    }

    /**
     * Forum user who just re-authenticated with Auth0 to open the ACP, or 0.
     */
    public function get_reauth_user_id()
    {
        return $this->reauth_user_id;
    }

    /**
     * Whether this forum account signs in through Auth0.
     */
    public function is_linked($user_id)
    {
        return $this->resolver->is_linked(self::NAME, $user_id);
    }

    /**
     * Complete the Auth0 callback.
     *
     * @return string The Auth0 subject, which phpBB looks up in its OAuth links
     * @throws exception With a language key, shown on the login page
     */
    public function perform_auth_login()
    {
        if (!($this->service_provider instanceof auth0)) {
            throw new exception('AUTH_PROVIDER_OAUTH_ERROR_INVALID_SERVICE_TYPE');
        }

        // phpBB also calls this when a signed-in member links an extra
        // account from the UCP. Members sign in only through Auth0, so that
        // is not offered.
        if ($this->request->variable('mode', '') !== 'login') {
            throw new exception('AUTH0_LINKING_DISABLED');
        }

        $state = $this->consume_state();

        if ($this->request->variable('error', '') !== '') {
            throw new exception('AUTH0_LOGIN_CANCELLED');
        }

        $code = $this->request->variable('code', '');
        if ($code === '') {
            throw new exception('AUTH0_LOGIN_FAILED');
        }

        try {
            $token = $this->service_provider->requestAccessToken($code, $state);
            $extra = $token->getExtraParams();
            $client_id = $this->get_service_credentials()['key'];
            $claims = id_token::claims($extra['id_token'] ?? null, auth0::issuer(), $client_id, time());
        } catch (\Exception $e) {
            error_log('[auth0] sign-in failed at the token step: ' . $e->getMessage());
            throw new exception('AUTH0_LOGIN_FAILED');
        }

        $reauth = login_state::parse_reauth($state);
        if ($reauth !== null) {
            return $this->complete_reauth($claims, $reauth[0], $reauth[1]);
        }

        $user_id = $this->resolver->mapped_user_id(self::NAME, $claims['sub']);
        if (!$user_id) {
            $user_id = $this->resolver->link_or_create(self::NAME, $claims);
        }

        $row = $this->check_can_sign_in($user_id);
        $this->groups->sync($user_id, $row['user_type'], id_token::roles($claims, $this->roles_claim()));
        $this->purge_stale_oauth_rows();

        $this->signed_in_user_id = $user_id;

        return $claims['sub'];
    }

    /**
     * phpBB uses this to re-check a stored token when linking accounts from
     * the login page. This board neither stores tokens nor links that way.
     */
    public function perform_token_auth()
    {
        throw new exception('AUTH0_LINKING_DISABLED');
    }

    /**
     * Auth0 URL that makes an admin type their credentials again before the ACP.
     *
     * The caller must already have ended the member's session: the callback
     * is the normal sign-in URL, and phpBB sends signed-in visitors away
     * from it.
     */
    public function reauth_url($user_id, $now)
    {
        $credentials = $this->get_service_credentials();
        $callback = generate_board_url() . '/ucp.php?mode=login&login=external&oauth_service=' . self::NAME;
        $storage = new token_storage($this->db, $this->user, $this->oauth_tokens_table, $this->oauth_states_table);

        $factory = new ServiceFactory();
        $factory->registerService('auth0', $this->get_external_service_class());
        $service = $factory->createService(
            'auth0',
            new Credentials($credentials['key'], $credentials['secret'], $callback),
            $storage,
            self::SCOPES
        );

        return $service->getAuthorizationUri([
            'state'   => login_state::generate_reauth($user_id, $now),
            'prompt'  => 'login',
            'max_age' => '0',
        ])->getAbsoluteUri();
    }

    /**
     * Admin re-authentication: the same member, having just typed their credentials.
     */
    protected function complete_reauth(array $claims, $expected_user_id, $started_at)
    {
        $now = time();
        $user_id = $this->resolver->mapped_user_id(self::NAME, $claims['sub']);

        if ($user_id !== $expected_user_id || $started_at < $now - login_state::REAUTH_TTL) {
            $this->log_reauth_failure($expected_user_id);
            throw new exception('AUTH0_REAUTH_FAILED');
        }
        if (!id_token::authenticated_since($claims, $started_at, $now)) {
            $this->log_reauth_failure($expected_user_id);
            throw new exception('AUTH0_REAUTH_FAILED');
        }

        $row = $this->check_can_sign_in($user_id);
        $this->groups->sync($user_id, $row['user_type'], id_token::roles($claims, $this->roles_claim()));
        $this->signed_in_user_id = $user_id;

        // Roles are synced first, so an Auth0 role removed since the last
        // sign-in already counts. Without admin rights this becomes an
        // ordinary sign-in.
        if ((int) $row['user_type'] !== USER_FOUNDER && $this->has_admin_permission($user_id)) {
            $this->reauth_user_id = $user_id;
        } else {
            error_log('[auth0] re-authenticated user_id=' . $user_id . ' no longer has ACP access');
        }

        return $claims['sub'];
    }

    /**
     * Check and spend the state stored when this sign-in began.
     *
     * The state is removed before it is compared, so it can never be used
     * twice, whatever the outcome.
     *
     * @return string The verified state
     * @throws exception When it is missing or does not match
     */
    protected function consume_state()
    {
        $presented = $this->request->variable('state', '', false, request_interface::GET);

        $storage = $this->service_provider->getStorage();
        $stored = $storage->retrieveAuthorizationState($this->service_provider->service());
        $storage->clearAuthorizationState($this->service_provider->service());

        // phpBB's token storage hands back the database row, not the value
        if (is_array($stored)) {
            $stored = isset($stored['oauth_state']) ? (string) $stored['oauth_state'] : '';
        } else if (!is_string($stored)) {
            $stored = '';
        }

        if ($presented === '' || $stored === '' || !hash_equals($stored, $presented)) {
            error_log('[auth0] sign-in refused: state missing or does not match this session');
            throw new exception('AUTH0_STATE_INVALID');
        }

        return $presented;
    }

    /**
     * @return array The user row
     * @throws exception For a missing, deactivated or system account
     */
    protected function check_can_sign_in($user_id)
    {
        $row = $this->resolver->load_user($user_id);

        if ($row === null) {
            error_log('[auth0] Auth0 identity is linked to missing forum user_id=' . (int) $user_id);
            throw new exception('AUTH0_ACCOUNT_CONFLICT');
        }
        if ((int) $row['user_type'] === USER_INACTIVE) {
            error_log('[auth0] refused sign-in for deactivated user_id=' . (int) $user_id);
            throw new exception('AUTH0_ACCOUNT_INACTIVE');
        }
        if ((int) $row['user_type'] === USER_IGNORE) {
            error_log('[auth0] refused sign-in for system account user_id=' . (int) $user_id);
            throw new exception('AUTH0_ACCOUNT_CONFLICT');
        }

        return $row;
    }

    protected function has_admin_permission($user_id)
    {
        $auth = new \phpbb\auth\auth();
        $userdata = $auth->obtain_user_data($user_id);
        if (!$userdata) {
            return false;
        }
        $auth->acl($userdata);

        return (bool) $auth->acl_get('a_');
    }

    protected function log_reauth_failure($user_id)
    {
        error_log('[auth0] ACP re-authentication failed for user_id=' . (int) $user_id);
        $this->log->add('admin', (int) $user_id, $this->user->ip, 'LOG_ADMIN_AUTH_FAIL');
    }

    protected function roles_claim()
    {
        return getenv('AUTH0_GROUPS_CLAIM') ?: self::DEFAULT_ROLES_CLAIM;
    }

    /**
     * Housekeeping phpBB itself never does.
     *
     * Tokens: this board no longer stores Auth0 tokens, so any left are old.
     * States: those whose session has ended belong to abandoned sign-ins.
     */
    protected function purge_stale_oauth_rows()
    {
        $provider = "'" . $this->db->sql_escape(self::NAME) . "'";

        $this->db->sql_query('DELETE FROM ' . $this->oauth_tokens_table . ' WHERE provider = ' . $provider);

        $this->db->sql_query('DELETE st
            FROM ' . $this->oauth_states_table . ' st
            LEFT JOIN ' . $this->sessions_table . ' s ON s.session_id = st.session_id
            WHERE st.provider = ' . $provider . '
                AND s.session_id IS NULL');
    }
}
