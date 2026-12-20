<?php
namespace teasel\auth0\console;

use phpbb\console\command\command;
use phpbb\db\driver\driver_interface;
use phpbb\user;
use Symfony\Component\Console\Input\InputArgument;
use Symfony\Component\Console\Input\InputInterface;
use Symfony\Component\Console\Input\InputOption;
use Symfony\Component\Console\Output\OutputInterface;
use teasel\auth0\service\group_sync;

/**
 * Cuts off the forum account linked to an Auth0 identity, straight away.
 *
 * The forum only hears from Auth0 at sign-in, and sign-ins are persistent,
 * so removing a role or blocking a user in Auth0 changes nothing until the
 * member next signs in. This ends every session and "remember me" key the
 * account holds, and takes it out of the groups that follow Auth0 roles.
 * Their next visit goes back through Auth0, which re-syncs the roles, or
 * refuses a blocked or deleted identity.
 *
 * Run by an operator (make forum-deprovision); nothing calls it on a web
 * request. Founders keep their groups, as on sign-in.
 */
class deprovision extends command
{
    /** phpBB's name for the Auth0 OAuth service, as stored in phpbb_oauth_accounts */
    const PROVIDER = 'auth.provider.oauth.service.auth0';

    /** @var driver_interface */
    protected $db;


    /** @var group_sync */
    protected $group_sync;

    /** @var string */
    protected $users_table;

    /** @var string */
    protected $oauth_accounts_table;

    /** @var string */
    protected $sessions_table;

    /** @var string */
    protected $sessions_keys_table;

    public function __construct(user $user, driver_interface $db, group_sync $group_sync, $users_table, $oauth_accounts_table, $sessions_table, $sessions_keys_table)
    {
        $this->db = $db;
        $this->group_sync = $group_sync;
        $this->users_table = $users_table;
        $this->oauth_accounts_table = $oauth_accounts_table;
        $this->sessions_table = $sessions_table;
        $this->sessions_keys_table = $sessions_keys_table;
        parent::__construct($user);
    }

    protected function configure()
    {
        $this
            ->setName('teasel:auth0:deprovision')
            ->setDescription('End the forum sessions of the account linked to an Auth0 user, and remove its Auth0-managed groups')
            ->addArgument('sub', InputArgument::REQUIRED, "Auth0 user_id, e.g. 'auth0|65f…'")
            ->addOption('dry-run', null, InputOption::VALUE_NONE, 'Report what would change without changing it');
    }

    protected function execute(InputInterface $input, OutputInterface $output)
    {
        $sub = trim((string) $input->getArgument('sub'));
        $dry_run = (bool) $input->getOption('dry-run');

        if (!preg_match('/^[A-Za-z0-9_-]+\|[A-Za-z0-9_.-]+$/', $sub)) {
            $output->writeln("<error>Not an Auth0 user_id: $sub</error>");
            return 2;
        }

        // Normally one account; sign-in refuses an identity linked to several,
        // but all of them are cut off here
        $accounts = $this->linked_accounts($sub);
        if (!$accounts) {
            $output->writeln("No forum account is linked to $sub. Nothing to do.");
            return 0;
        }

        foreach ($accounts as $row) {
            $this->deprovision_account($row, $sub, $dry_run, $output);
        }
        return 0;
    }

    protected function deprovision_account(array $row, $sub, $dry_run, OutputInterface $output)
    {
        $user_id = (int) $row['user_id'];
        $is_founder = (int) $row['user_type'] === USER_FOUNDER;
        $groups = $is_founder ? [] : $this->group_sync->managed_groups($user_id);

        $output->writeln(sprintf(
            '%s → forum user %d (%s)%s',
            $sub,
            $user_id,
            $row['username'],
            $is_founder ? ', a founder: groups are left alone' : ''
        ));
        $output->writeln(sprintf(
            '  sessions: %d, persistent-login keys: %d, managed groups: %s',
            $this->count_rows($this->sessions_table, 'session_user_id', $user_id),
            $this->count_rows($this->sessions_keys_table, 'user_id', $user_id),
            $groups ? implode(', ', $groups) : 'none'
        ));

        if ($dry_run) {
            $output->writeln('  Dry run: nothing changed.');
            return;
        }

        // Groups first, so no page view in between still has the rights
        if (!$is_founder) {
            $this->group_sync->sync($user_id, $row['user_type'], []);
        }
        // What phpBB itself runs on a password change: deletes every
        // persistent-login key and every session of the account
        $this->user->reset_login_keys($user_id);

        error_log(sprintf('[auth0] deprovisioned user_id=%d removed=[%s]', $user_id, implode(',', $groups)));
        $output->writeln('  Done: sessions and persistent-login keys deleted' . ($groups ? ', groups removed.' : '.'));
    }

    /**
     * @return array[] user_id, username and user_type of each linked account
     */
    protected function linked_accounts($sub)
    {
        $sql = 'SELECT u.user_id, u.username, u.user_type
            FROM ' . $this->oauth_accounts_table . ' o
            JOIN ' . $this->users_table . " u ON u.user_id = o.user_id
            WHERE o.provider = '" . $this->db->sql_escape(self::PROVIDER) . "'
                AND o.oauth_provider_id = '" . $this->db->sql_escape($sub) . "'";
        $result = $this->db->sql_query($sql);
        $rows = $this->db->sql_fetchrowset($result);
        $this->db->sql_freeresult($result);
        return $rows ?: [];
    }

    protected function count_rows($table, $column, $user_id)
    {
        $result = $this->db->sql_query('SELECT COUNT(*) AS n FROM ' . $table . ' WHERE ' . $column . ' = ' . (int) $user_id);
        $n = (int) $this->db->sql_fetchfield('n');
        $this->db->sql_freeresult($result);
        return $n;
    }
}
