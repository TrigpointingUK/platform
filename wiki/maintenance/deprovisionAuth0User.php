<?php
/**
 * Cut a wiki account off from rights it got through Auth0.
 *
 * Run after an Auth0 role is removed, or an account is blocked or deleted.
 * Auth0 only reaches the wiki at login, so this:
 *  - removes the groups that PluggableAuth groupsync manages (sysop), and
 *  - invalidates all the account's wiki sessions.
 *
 * The next login goes back through Auth0. Groupsync re-adds any group the
 * person is still entitled to, and a blocked or deleted identity can't log in.
 *
 * Usage (inside the MediaWiki container):
 *   php maintenance/run.php deprovisionAuth0User --sub 'auth0|abc123' [--dry-run]
 *   php maintenance/run.php deprovisionAuth0User --user 'Wiki name' [--dry-run]
 *
 * See docs/runbooks/wiki-deprovision.md.
 */

require_once __DIR__ . '/Maintenance.php';

use MediaWiki\Maintenance\Maintenance;

class DeprovisionAuth0User extends Maintenance {
	public function __construct() {
		parent::__construct();
		$this->addDescription(
			'Remove Auth0-managed groups from a wiki account and end its sessions.'
		);
		$this->addOption( 'sub', 'Auth0 subject (user_id), e.g. auth0|abc123', false, true );
		$this->addOption( 'user', 'Wiki username, for accounts with no Auth0 link', false, true );
		$this->addOption( 'dry-run', 'Show what would change without changing anything' );
	}

	public function execute() {
		$sub = $this->getOption( 'sub' );
		$name = $this->getOption( 'user' );
		if ( ( $sub === null ) === ( $name === null ) ) {
			$this->fatalError( 'Give exactly one of --sub or --user' );
		}
		$dryRun = $this->hasOption( 'dry-run' );
		$services = $this->getServiceContainer();
		$userFactory = $services->getUserFactory();

		$users = [];
		if ( $sub !== null ) {
			$ids = $this->getReplicaDB()->newSelectQueryBuilder()
				->select( 'oidc_user' )
				->from( 'openid_connect' )
				->where( [ 'oidc_subject' => $sub ] )
				->caller( __METHOD__ )
				->fetchFieldValues();
			foreach ( $ids as $id ) {
				$users[] = $userFactory->newFromId( (int)$id );
			}
		} else {
			$user = $userFactory->newFromName( $name );
			if ( $user !== null ) {
				$users[] = $user;
			}
		}
		$users = array_filter( $users, static fn ( $u ) => $u->isRegistered() );
		if ( !$users ) {
			$this->fatalError( 'No wiki account found for ' . ( $sub ?? $name ) );
		}

		$managedGroups = $this->getManagedGroups();
		$groupManager = $services->getUserGroupManager();
		$sessionManager = $services->getSessionManager();
		$prefix = $dryRun ? '[dry run] would ' : '';

		foreach ( $users as $user ) {
			$this->output( 'Wiki account: ' . $user->getName() . ' (id ' . $user->getId() . ")\n" );
			$current = $groupManager->getUserGroups( $user );
			foreach ( array_intersect( $managedGroups, $current ) as $group ) {
				if ( !$dryRun ) {
					$groupManager->removeUserFromGroup( $user, $group );
				}
				$this->output( "  {$prefix}remove group: $group\n" );
			}
			if ( !$dryRun ) {
				$sessionManager->invalidateSessionsForUser( $user );
			}
			$this->output( "  {$prefix}invalidate all sessions\n" );
		}
	}

	/**
	 * Groups that PluggableAuth groupsync maps from Auth0 claims.
	 * @return string[]
	 */
	private function getManagedGroups(): array {
		$groups = [];
		$config = $this->getConfig()->get( 'PluggableAuth_Config' );
		foreach ( $config as $plugin ) {
			foreach ( $plugin['groupsyncs'] ?? [] as $sync ) {
				foreach ( array_keys( $sync['map'] ?? [] ) as $group ) {
					$groups[] = trim( $group );
				}
			}
		}
		return array_values( array_unique( $groups ) );
	}
}

$maintClass = DeprovisionAuth0User::class;
require_once RUN_MAINTENANCE_IF_MAIN;
