<?php
namespace teasel\auth0\service;

use phpbb\db\driver\driver_interface;

/**
 * Keeps forum group membership in line with the member's Auth0 roles.
 *
 * Runs on every Auth0 sign-in, before phpBB creates the session, so a role
 * removed in Auth0 takes the matching forum rights away at the next sign-in.
 * To take them away at once, run make forum-deprovision (console/deprovision.php).
 */
class group_sync
{
    /**
     * Auth0 role => phpBB special group.
     *
     * Membership of every group named here follows the roles: added when one
     * of its roles is present, removed when none is. Groups not named here are
     * never touched, and founders are never changed.
     *
     * This decides who administers the forum, so it lives in reviewed code
     * rather than in configuration.
     */
    const ROLE_GROUPS = [
        'forum-admin' => 'ADMINISTRATORS',
        'api-admin'   => 'ADMINISTRATORS',
    ];

    /** @var driver_interface */
    protected $db;

    /** @var string */
    protected $root_path;

    /** @var string */
    protected $php_ext;

    /** @var string */
    protected $groups_table;

    /** @var string */
    protected $user_group_table;

    public function __construct(driver_interface $db, $root_path, $php_ext, $groups_table, $user_group_table)
    {
        $this->db = $db;
        $this->root_path = $root_path;
        $this->php_ext = $php_ext;
        $this->groups_table = $groups_table;
        $this->user_group_table = $user_group_table;
    }

    /**
     * Which managed groups to join and leave.
     *
     * Several roles may map to one group; the group is wanted if any of them
     * is present.
     *
     * @param string[] $roles   Auth0 role names
     * @param string[] $current Managed groups the member is in now
     * @param array    $map     Role => group
     * @return array ['add' => string[], 'remove' => string[]]
     */
    public static function plan(array $roles, array $current, array $map = self::ROLE_GROUPS)
    {
        $wanted = [];
        foreach ($map as $role => $group) {
            if (in_array($role, $roles, true)) {
                $wanted[$group] = true;
            }
        }

        $plan = ['add' => [], 'remove' => []];
        foreach (array_unique(array_values($map)) as $group) {
            $is_member = in_array($group, $current, true);
            if (isset($wanted[$group]) && !$is_member) {
                $plan['add'][] = $group;
            } else if (!isset($wanted[$group]) && $is_member) {
                $plan['remove'][] = $group;
            }
        }

        return $plan;
    }

    /**
     * Bring the member's managed groups in line with their roles.
     *
     * @return array The plan that was applied
     */
    public function sync($user_id, $user_type, array $roles)
    {
        $user_id = (int) $user_id;
        if ((int) $user_type === USER_FOUNDER) {
            return ['add' => [], 'remove' => []];
        }

        $group_ids = $this->special_group_ids(array_unique(array_values(self::ROLE_GROUPS)));
        $plan = self::plan($roles, $this->current_groups($user_id, $group_ids));

        if (!$plan['add'] && !$plan['remove']) {
            return $plan;
        }

        if (!function_exists('group_user_add')) {
            include_once($this->root_path . 'includes/functions_user.' . $this->php_ext);
        }

        // phpBB's helpers also fix the default group, clear the cached
        // permissions and write the admin log
        foreach ($plan['add'] as $name) {
            if (isset($group_ids[$name])) {
                group_user_add($group_ids[$name], [$user_id]);
            }
        }
        foreach ($plan['remove'] as $name) {
            if (isset($group_ids[$name])) {
                group_user_del($group_ids[$name], [$user_id]);
            }
        }

        error_log(sprintf(
            '[auth0] group sync user_id=%d added=[%s] removed=[%s]',
            $user_id,
            implode(',', $plan['add']),
            implode(',', $plan['remove'])
        ));

        return $plan;
    }

    /**
     * Managed groups (those in ROLE_GROUPS) the member belongs to.
     *
     * @return string[]
     */
    public function managed_groups($user_id)
    {
        $group_ids = $this->special_group_ids(array_unique(array_values(self::ROLE_GROUPS)));
        return $this->current_groups((int) $user_id, $group_ids);
    }

    /**
     * @return array group name => group id
     */
    protected function special_group_ids(array $names)
    {
        $sql = 'SELECT group_id, group_name
            FROM ' . $this->groups_table . '
            WHERE group_type = ' . GROUP_SPECIAL . '
                AND ' . $this->db->sql_in_set('group_name', $names);
        $result = $this->db->sql_query($sql);

        $ids = [];
        while ($row = $this->db->sql_fetchrow($result)) {
            $ids[$row['group_name']] = (int) $row['group_id'];
        }
        $this->db->sql_freeresult($result);

        return $ids;
    }

    /**
     * @return string[] Names of the given groups the member belongs to
     */
    protected function current_groups($user_id, array $group_ids)
    {
        if (!$group_ids) {
            return [];
        }

        $sql = 'SELECT group_id
            FROM ' . $this->user_group_table . '
            WHERE user_id = ' . (int) $user_id . '
                AND ' . $this->db->sql_in_set('group_id', array_values($group_ids));
        $result = $this->db->sql_query($sql);

        $names = array_flip($group_ids);
        $current = [];
        while ($row = $this->db->sql_fetchrow($result)) {
            $current[] = $names[(int) $row['group_id']];
        }
        $this->db->sql_freeresult($result);

        return $current;
    }
}
