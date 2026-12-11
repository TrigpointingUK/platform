<?php
/**
 * Boots phpBB for the e2e helper scripts.
 *
 * Run them inside the forum container as www-data, so the file cache they
 * update stays writable by Apache.
 */
if (PHP_SAPI !== 'cli') {
    exit(1);
}

define('IN_PHPBB', true);
$phpbb_root_path = '/var/www/html/';
$phpEx = 'php';

include($phpbb_root_path . 'common.' . $phpEx);
include_once($phpbb_root_path . 'includes/functions_user.' . $phpEx);

$user->session_begin(false);
$auth->acl($user->data);
$user->setup();
