# teasel/auth0: Auth0 sign-in for the TrigpointingUK forum

Members sign in to the forum with their TrigpointingUK (Auth0) account. A
username/password form remains as a break-glass route, for **founder accounts
only**.

phpBB's own OAuth provider (`auth_method = oauth`) drives the flow. This
extension adds the Auth0 service it calls, and enforces the sign-in policy
through phpBB events.

## How a sign-in works

1. A login link or a members-only page sends the visitor to
   `ucp.php?mode=login&login=external&oauth_service=auth.provider.oauth.service.auth0&redirect=…`.
   Apache also redirects plain `ucp.php?mode=login` there.
2. The extension remembers the `redirect` page in a short-lived cookie,
   because the OAuth callback URL is fixed. `service/auth0.php` then sends
   the visitor to Auth0 with:
   - a random `state`, stored against the phpBB session (stops login CSRF);
   - a PKCE challenge, so an intercepted code can't be redeemed.
3. Auth0 returns to the same URL with `code` and `state`. In
   `service/provider.php`, `perform_auth_login()`:
   - checks and spends the state;
   - exchanges the code, sending the PKCE verifier;
   - validates the ID token (issuer, audience, lifetime), the only token used.
     Auth0's access and refresh tokens are never stored.
   - finds the forum account linked to the Auth0 `sub`. On first sign-in it
     links or creates one (see below).
   - refuses deactivated accounts;
   - syncs Auth0 roles to forum groups;
   - returns the `sub`.
4. phpBB then finishes the sign-in itself: ban check, session, redirect.
   `event/subscriber.php` makes the session persistent, as far as the board's
   "remember me" settings allow, and sends the member back to the page they
   started from.

If Auth0 comes back with an error instead of a code, the login page shows a
message rather than sending the visitor straight back to Auth0. On a
members-only page, the page's script sends a guest to Auth0 automatically.
It does this at most twice in two minutes, and never when the page shows a
sign-in error.

## First sign-in: linking and creating accounts

Run by `service/user_resolver.php`, serialised with a MySQL named lock:

- The email must be verified in Auth0. Otherwise nothing is linked or created,
  because anyone can sign up to Auth0 with someone else's address.
- An existing account with that email is linked. If several accounts share the
  address, the one with the most posts wins, then the most recent visit.
- These are never linked automatically: founder accounts, and accounts already
  linked to another Auth0 identity. The member is told to contact the
  administrators.
- Linking an existing account ends all its sessions and replaces its forum
  password with a random one, because whoever used it before may not own the
  address.
- Otherwise a new account is created: username from the Auth0 nickname, never
  the email address. It joins Registered users, and Newly registered users
  while `new_member_post_limit` applies.

## Administrators

**Role sync.** On every Auth0 sign-in, before the session exists,
`service/group_sync.php` brings group membership in line with the roles in the
ID token claim `https://trigpointing.uk/roles` (env `AUTH0_GROUPS_CLAIM`):

| Auth0 role | Forum group |
| --- | --- |
| `forum-admin` | ADMINISTRATORS |
| `api-admin` | ADMINISTRATORS |

The group is added when either role is present and removed when neither is.
Other groups are never touched, and neither are founders. The map is in code
(`group_sync::ROLE_GROUPS`) on purpose. phpBB's own helpers make the changes,
so they also appear in the ACP admin log.

**Opening the ACP.** phpBB asks for re-authentication before the ACP:

- **Auth0-linked administrators** are sent to Auth0 with `prompt=login` and
  `max_age=0`, so they type their credentials again. The ID token's
  `auth_time` must be recent, and the identity must be theirs. phpBB then
  gives them a non-persistent admin session and opens the ACP. Their ordinary
  session ends when re-authentication starts, so abandoning it signs them out.
- **Founders** use phpBB's normal password re-authentication.

Both outcomes are written to the ACP admin log (`LOG_ADMIN_AUTH_SUCCESS` /
`LOG_ADMIN_AUTH_FAIL`).

## Removing someone's access at once

Role sync only runs at sign-in, and sign-ins are persistent, so removing a
role or blocking someone in Auth0 changes nothing on the forum until their
next sign-in. To cut them off now, run
`make forum-deprovision SUB='auth0|…' [DRY_RUN=1]`, which runs
`bin/phpbbcli.php teasel:auth0:deprovision` (`console/deprovision.php`) in
the running task, as `www-data`. For each forum account linked to that
Auth0 identity it:

- removes the role-managed groups (founders excepted), as sign-in would with
  no roles;
- deletes every session and persistent-login key, using phpBB's own
  `reset_login_keys()` (what a password change does).

The next visit goes back through Auth0, which re-syncs the roles, or refuses
a blocked or deleted identity. Nothing runs it automatically; see
`docs/runbooks/forum-deprovision.md`.

## Break-glass: founder password sign-in

For when Auth0 is down or misconfigured:

1. Open `https://forum.trigpointing.uk/ucp.php?mode=login&local=1`.
2. Sign in with a **founder** account's forum username and password.
3. Open the ACP and give the password again.

The server enforces this in `core.auth_login_session_create_before`, the one
point every password sign-in passes through: anyone else is refused, whether or
not their password was right. The form posts back to `?local=1` by itself, so
it works without JavaScript. Keep the founder passwords long, random and stored
safely: this form is reachable from the internet, and phpBB's only throttle is
a captcha after three failures.

phpBB's `mode=register`, `mode=sendpassword` and `mode=login_link` pages are
closed. Apache blocks the plain URLs, and the extension checks the mode phpBB
reads, including from a POST body. `login_link` matters most: it accepts a
forum password without raising the event above.

## What members cannot change in the UCP

- **Linked accounts.** The page is closed. Unlinking would hide the account
  from `forum-deprovision` and from the ACP re-authentication check.
- **Email address.** A first Auth0 sign-in is matched on it, and phpBB would
  accept a new one without proof. Administrators can still change it in the
  ACP: check first that the member owns the address. Changing the address on
  trigpointing.uk does not change it here.

## Real visitor IP

Behind Cloudflare and the load balancer, `REMOTE_ADDR` is a load-balancer
node, so `event/session_listener.php` substitutes `CF-Connecting-IP`. It does
so only when the connection comes from a private address; the load balancer
accepts only Cloudflare. This keeps phpBB's session IP check from logging
members out whenever a request arrives through a different node. It also makes
IP bans, login limits and poster IPs refer to real visitors.

## Settings

Environment, from the ECS task definition:

| Variable | Purpose |
| --- | --- |
| `AUTH0_DOMAIN` | Auth0 custom domain, e.g. `auth.trigpointing.uk` |
| `AUTH0_CLIENT_ID`, `AUTH0_CLIENT_SECRET` | the forum application in Auth0 |
| `AUTH0_GROUPS_CLAIM` | roles claim (default `https://trigpointing.uk/roles`) |

Auth0 must allow the callback
`https://forum.trigpointing.uk/ucp.php?mode=login&login=external&oauth_service=auth.provider.oauth.service.auth0`.

Recommended board settings (ACP → General → Server configuration):

| Setting | Value | Why |
| --- | --- | --- |
| Security → Allow persistent logins | Yes | Members stay signed in between visits |
| Security → Persistent login key expiration length | 30 days | How long "remember me" lasts without a visit |
| Security → Session IP validation | A.B.C | Tolerates a changing last octet; persistent logins cover larger changes |
| Cookie → Cookie domain | `forum.trigpointing.uk` | Keeps forum cookies away from the other subdomains |
| Cookie → Cookie name | a new value | Change it with the domain, so old cookies are ignored |

## Tests

- `make forum-test`: PHP lint plus unit tests of the pure helpers
  (`forum/tests/unit/run.php`).
- `make forum-e2e`: builds the real image and installs phpBB on MySQL.
  Against a fake Auth0, it drives every route above: CSRF, PKCE, linking,
  the closed pages, deactivation, role sync, the break-glass form, ACP
  re-authentication, persistent sessions and the deprovision command. See
  `forum/tests/e2e/run.sh`.

CI runs both before building the image. Merging to `main` deploys straight to
production, and the forum has no staging.

## Logging

Lines start `[auth0]` and go to the container log through PHP's `error_log`.
They give forum user ids, never email addresses or tokens.
