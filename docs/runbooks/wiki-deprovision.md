# Removing someone's wiki access

The wiki takes its rights from Auth0 only at login: PluggableAuth groupsync maps
the `https://trigpointing.uk/roles` claim (`wiki-admin`, `api-admin`) to `sysop`.
After that, the wiki never checks back with Auth0. So when you do any of these in
Auth0:

- remove the `wiki-admin` or `api-admin` role,
- block a user,
- delete a user,

their existing wiki session carries on (sessions last 12–24 hours idle, renewed by
activity). Run the step below to end it.

## Steps

1. Find the person's Auth0 `user_id` (for example `auth0|65f…`): the Auth0
   dashboard, or `user.auth0_user_id` in Postgres. For a deletion, take it
   **before** deleting, because account deletion clears it.
2. Make the change in Auth0 (role removal is in Terraform: `terraform/modules/auth0/main.tf`).
3. Preview, then run:

   ```bash
   make wiki-deprovision SUB='auth0|65f…' DRY_RUN=1
   make wiki-deprovision SUB='auth0|65f…'
   ```

   This removes `sysop` (every group in the groupsync map) and invalidates all the
   account's wiki sessions. For a legacy wiki account with no Auth0 link, run the
   script by name from `make ecs-exec-mediawiki`:
   `php maintenance/run.php deprovisionAuth0User --user 'Name'`.

The forum needs the same step: [forum-deprovision.md](forum-deprovision.md).

On their next login the person goes back through Auth0. Groupsync gives `sysop` back
if they still have the role, and a blocked or deleted identity can't log in at all.

## Members who delete their own account

Self-service deletion (`POST /v1/users/me/account-deletion`) removes the Auth0 user but doesn't
touch the wiki. Their wiki session ends once they stop using it, and they can't log
in again. No step is needed unless there is a reason to cut them off at once.

## Background

Security audit finding #36. Remember-me tokens and bot passwords are turned off in
`wiki/LocalSettings.php`, so the session is the only wiki credential to revoke.
