<?php
namespace teasel\auth0\event;

use phpbb\auth\auth;
use phpbb\config\config;
use phpbb\language\language;
use phpbb\log\log_interface;
use phpbb\request\request_interface;
use phpbb\template\template;
use phpbb\user;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;
use teasel\auth0\service\login_state;
use teasel\auth0\service\provider;

/**
 * Sign-in policy for a board where members sign in only through Auth0.
 *
 *  - Auth0 sign-ins get a persistent session (if the board allows them) and
 *    return the member to the page they started from.
 *  - The password form is the break-glass route and works only for founder
 *    accounts, whatever page or URL it is posted from.
 *  - Auth0-linked administrators re-authenticate for the ACP with Auth0;
 *    founders keep using their password.
 */
class subscriber implements EventSubscriberInterface
{
    /** Cookie (after phpBB's cookie-name prefix) holding the page to return to */
    const RETURN_COOKIE = 'auth0_return';

    /** How long a sign-in may take before the return page is forgotten, in seconds */
    const RETURN_TTL = 900;

    /** @var auth */
    protected $auth;

    /** @var config */
    protected $config;

    /** @var language */
    protected $language;

    /** @var log_interface */
    protected $log;

    /** @var provider */
    protected $provider;

    /** @var request_interface */
    protected $request;

    /** @var template */
    protected $template;

    /** @var user */
    protected $user;

    /** @var string */
    protected $root_path;

    /** @var string */
    protected $php_ext;

    public function __construct(
        auth $auth,
        config $config,
        language $language,
        log_interface $log,
        provider $provider,
        request_interface $request,
        template $template,
        user $user,
        $root_path,
        $php_ext
    ) {
        $this->auth = $auth;
        $this->config = $config;
        $this->language = $language;
        $this->log = $log;
        $this->provider = $provider;
        $this->request = $request;
        $this->template = $template;
        $this->user = $user;
        $this->root_path = $root_path;
        $this->php_ext = $php_ext;
    }

    public static function getSubscribedEvents()
    {
        return [
            'core.user_setup'                       => 'load_language',
            'core.login_box_before'                 => 'before_login_box',
            'core.login_box_modify_template_data'   => 'explain_password_form',
            'core.auth_login_session_create_before' => 'enforce_login_policy',
            'core.login_box_redirect'               => 'return_after_login',
            // After phpBB assigns its own template variables, so S_LOGIN_ACTION can be changed
            'core.page_header_after'                => 'set_template_vars',
        ];
    }

    public function load_language($event)
    {
        $lang_set_ext = $event['lang_set_ext'];
        $lang_set_ext[] = ['ext_name' => 'teasel/auth0', 'lang_set' => 'common'];
        $event['lang_set_ext'] = $lang_set_ext;
    }

    public function before_login_box($event)
    {
        // Auth0 sent the visitor back with an error and no code: cancelled,
        // a blocked account, or refused by an Auth0 Action. phpBB would send
        // them straight back to Auth0, which can loop; show the error instead.
        if ($this->is_auth0_error_return()) {
            // OAuth error codes are [a-z_]; anything else could forge log lines
            error_log('[auth0] Auth0 returned an error: ' . preg_replace('/[^a-z_]/', '', $this->request->variable('error', '')));
            $event['err'] = $this->language->lang('AUTH0_LOGIN_CANCELLED');
            return;
        }

        if ($event['admin']) {
            $this->start_admin_reauth();
            return;
        }

        // Starting an Auth0 sign-in: remember where to come back to, because
        // phpBB's OAuth callback URL is fixed and cannot carry it
        if ($this->request->variable('login', '') === 'external' && !$this->request->is_set('code', request_interface::GET)) {
            $this->remember_return_target((string) $event['redirect']);
        }
    }

    public function explain_password_form($event)
    {
        if ($event['admin'] || $this->request->variable('local', '') !== '1') {
            return;
        }

        $data = $event['login_box_template_data'];
        $data['LOGIN_EXPLAIN'] = $this->language->lang('AUTH0_PASSWORD_FORM_EXPLAIN');
        $event['login_box_template_data'] = $data;
    }

    /**
     * Runs after the credentials are checked and before phpBB creates the session.
     */
    public function enforce_login_policy($event)
    {
        $login = $event['login'];
        $user_row = (isset($login['user_row']) && is_array($login['user_row'])) ? $login['user_row'] : [];
        $user_id = isset($user_row['user_id']) ? (int) $user_row['user_id'] : ANONYMOUS;

        // phpBB's OAuth provider handles exactly the requests that name an OAuth service
        if ($this->request->is_set('oauth_service')) {
            if ($login['status'] != LOGIN_SUCCESS) {
                return;
            }

            if ($user_id === ANONYMOUS || $this->provider->get_signed_in_user_id() !== $user_id) {
                $event['login'] = $this->refusal('AUTH0_LOGIN_FAILED');
                return;
            }

            if ($this->provider->get_reauth_user_id() === $user_id) {
                // phpBB swaps in an admin session and opens the ACP. Admin
                // sessions are never persistent.
                $event['admin'] = 1;
                $event['autologin'] = false;
                $this->log->add('admin', $user_id, $this->user->ip, 'LOG_ADMIN_AUTH_SUCCESS');
            } else {
                // Stay signed in, for as long as the board's persistent-login settings allow
                $event['autologin'] = true;
            }
            return;
        }

        // Everything else came from the password form. Only founders, the
        // break-glass accounts, may use it, whether or not the password was
        // right, so the form reveals nothing about other accounts.
        if (!isset($user_row['user_type']) || (int) $user_row['user_type'] !== USER_FOUNDER) {
            if ($login['status'] == LOGIN_SUCCESS) {
                error_log('[auth0] refused password sign-in for non-founder user_id=' . $user_id);
            }
            $event['login'] = $this->refusal('AUTH0_PASSWORD_LOGIN_FOUNDERS_ONLY');
        }
    }

    public function return_after_login($event)
    {
        $target = $this->take_return_target();

        if ($this->provider->get_reauth_user_id() > 0) {
            // phpBB adds the new admin session's sid, which the ACP requires
            $event['redirect'] = $this->root_path . 'adm/index.' . $this->php_ext;
        } else if ($target !== '' && !$event['admin'] && $this->provider->get_signed_in_user_id() > 0) {
            $event['redirect'] = $target;
        }
    }

    public function set_template_vars($event)
    {
        $vars = ['S_AUTH0_PASSWORD_FORM' => $this->shows_password_form()];

        // Break-glass page: post the form back to itself, so that it (and any
        // error) shows again rather than Apache sending the post to Auth0.
        // This works without JavaScript.
        if (!defined('ADMIN_START') && $this->request->variable('local', '') === '1') {
            $vars['S_LOGIN_ACTION'] = append_sid($this->root_path . 'ucp.' . $this->php_ext, 'mode=login&amp;local=1');
        }

        $this->template->assign_vars($vars);
    }

    /**
     * Send an Auth0-linked administrator to Auth0 to type their credentials again.
     *
     * Founders are left to phpBB's own password re-authentication.
     */
    protected function start_admin_reauth()
    {
        $data = $this->user->data;

        if (empty($data['is_registered']) || (int) $data['user_type'] === USER_FOUNDER) {
            return;
        }
        // phpBB refuses everyone else straight after this event
        if (!$this->auth->acl_get('a_') || !$this->provider->is_linked($data['user_id'])) {
            return;
        }

        $user_id = (int) $data['user_id'];

        // The Auth0 callback is the ordinary sign-in URL, which phpBB sends
        // signed-in members away from, so end this session first. On success
        // phpBB opens the ACP with a new, admin session.
        $this->user->session_kill();

        error_log('[auth0] ACP re-authentication started for user_id=' . $user_id);
        redirect($this->provider->reauth_url($user_id, time()), false, true);
    }

    /**
     * Whether this page shows the username/password form rather than hiding it.
     */
    protected function shows_password_form()
    {
        if (defined('ADMIN_START') || $this->request->variable('local', '') === '1') {
            return true;
        }

        // The Apache rules also leave the form alone when signing in to reach the ACP
        return strpos(str_replace('%2F', '/', $this->request->variable('redirect', '')), 'adm/') === 0;
    }

    protected function is_auth0_error_return()
    {
        return $this->request->variable('login', '') === 'external'
            && $this->request->is_set('oauth_service')
            && $this->request->is_set('error', request_interface::GET)
            && !$this->request->is_set('code', request_interface::GET);
    }

    protected function remember_return_target($redirect)
    {
        $target = login_state::sanitise_redirect($redirect);

        if ($target === '') {
            $this->user->set_cookie(self::RETURN_COOKIE, '', time() - 3600);
        } else {
            $this->user->set_cookie(self::RETURN_COOKIE, $target, time() + self::RETURN_TTL);
        }
    }

    protected function take_return_target()
    {
        $name = $this->config['cookie_name'] . '_' . self::RETURN_COOKIE;
        if (!$this->request->is_set($name, request_interface::COOKIE)) {
            return '';
        }

        $value = $this->request->variable($name, '', true, request_interface::COOKIE);
        $this->user->set_cookie(self::RETURN_COOKIE, '', time() - 3600);

        return login_state::sanitise_redirect($value);
    }

    protected function refusal($language_key)
    {
        return [
            'status'    => LOGIN_ERROR_EXTERNAL_AUTH,
            'error_msg' => $language_key,
            'user_row'  => ['user_id' => ANONYMOUS],
        ];
    }
}
