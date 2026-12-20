# Removing someone's forum access

The forum takes its rights from Auth0 only at sign-in: role sync maps the
`https://trigpointing.uk/roles` claim (`forum-admin`, `api-admin`) to the
ADMINISTRATORS group. After that it never checks back with Auth0, and
sign-ins are persistent ("remember me", 30 days). So when you do any of these
in Auth0:

- remove the `forum-admin` or `api-admin` role,
- block a user,
- delete a user,

their forum session carries on, with the same groups, until they next sign
in. The ACP itself is safe (it always asks Auth0 again), but moderator powers
and posting are not. Run the step below to end it.

## Steps

1. Find the person's Auth0 `user_id` (for example `auth0|65f…`): the Auth0
   dashboard, or `user.auth0_user_id` in Postgres. For a deletion, take it
   **before** deleting, because account deletion clears it.
2. Make the change in Auth0 (role removal is in Terraform: `terraform/modules/auth0/main.tf`).
3. Preview, then run:

   ```bash
   make forum-deprovision SUB='auth0|65f…' DRY_RUN=1
   make forum-deprovision SUB='auth0|65f…'
   ```

   For every forum account linked to that identity, this removes the
   role-managed groups (never a founder's) and deletes all sessions and
   persistent-login keys. The changes appear in the ACP admin log.
4. Do the same for the wiki: [wiki-deprovision.md](wiki-deprovision.md).

On their next visit the person goes back through Auth0. Role sync gives the
groups back if they still have the role, and a blocked or deleted identity
can't sign in at all. Forum password sign-in is for founders only, so there is
no other way back in.

## Background

Security audit run-2 finding #11. The command is `console/deprovision.php` in
the `teasel/auth0` extension, run through phpBB's own `bin/phpbbcli.php` as
`www-data` (so phpBB's file cache stays writable by Apache). It is never run
on a web request. `make forum-e2e` covers it.
