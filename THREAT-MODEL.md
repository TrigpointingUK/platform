# Threat model: Trigpointing.uk platform
<!-- threat-model-format: 1 -->

> Written from a read of the code on 2026-12-10 and revised on 2026-12-20, after
> two audit runs were triaged. Statements marked `(assumed)` are not shown by the
> repository and need an owner to confirm them.

## System
Trigpointing.uk is a community site where members log visits to survey trigpoints and upload photos.
It is one public multi-user service on AWS: Cloudflare → ALB → ECS Fargate, with a FastAPI REST API (`api/`),
a React SPA (`web/`), and phpBB (`forum/`) and MediaWiki (`wiki/`) that run in production only. All four use
Auth0 for sign-in. The API's data lives in RDS PostgreSQL; the forum and wiki use a separate RDS MySQL
instance. Valkey caches API responses and holds wiki sessions, and photos sit in S3 behind a CDN.
The develop branch deploys to staging (trigpointing.me) and main deploys to production (trigpointing.uk).
These parts do not ship: `api/tests/`, `web/**/*.test.*`, `locust/`, `cad/`, `Blender/`, `res/`, `help-videos/`, `extraction/`, `dbt/`.

## Principals
- P1 Anonymous visitor: anyone on the internet. Controls: every request header (including `X-Forwarded-For`),
  query parameters and bodies sent to public routes, tile and download requests.
  Trusted for: nothing.
- P2 Signed-in member: holds an Auth0 access token with no API permissions. Controls: their own logs, photos,
  avatar, profile, lists, rich-text log comments, and chat messages, which also steer the chat model's output.
  Trusted for: creating and changing their own content only.
- P3 Third-party application: an Auth0 client that is not first-party, acting for a member with consent.
  Controls: the same requests as P2. Trusted for: what the member consented to (see N2).
- P4 Administrator: a member with the Auth0 `api-admin` role, whose token carries `api:admin` after step-up
  (`docs/auth/admin-scope-step-up.md`). Controls: site data, user merge, migration and account deletion.
  Trusted for: all site data. Also reaches the admin web tools behind the ALB.
- P5 Auth0 tenant and Actions: the identity provider. Calls `POST /v1/users` with a shared secret
  after a registration. Trusted for: identity claims and role assignment.
- P6 Operators: maintainers with AWS, Terraform, bastion (SSM), GitHub Actions and Secrets Manager access.
  Trusted for: everything.
- P7 Upstream services: OS Maps API, OpenAI, AWS Rekognition and SES. Trusted for: availability only.
  Model output from OpenAI is treated as controlled by P2.

Deployment facts:
- The site is internet-facing behind Cloudflare. With `enable_cloudflare_ssl = true` (set in
  `terraform/common/terraform.tfvars`), the ALB security group accepts HTTPS only from Cloudflare's published
  IP ranges, and port 80 is closed (`terraform/common/alb.tf`). The origin does not use authenticated origin
  pulls `(assumed)`, so any Cloudflare-proxied zone can still reach it with a forged `Host` header.
- Staging and production share one RDS PostgreSQL instance, with separate databases and credentials
  (`scripts/set-db-env-{staging,production}.sh`).
- Staging and production also share one Valkey (`terraform/common/valkey.tf`; both environments'
  `redis_url`). API cache keys carry an environment prefix; anything that omits it is shared.
- The repository is public. The SPA caches Auth0 tokens, including refresh tokens, in `localStorage`
  (`web/src/main.tsx`).

## Assets
- A1 Member personal data: email and the Auth0 user ID in the `user` table.
  Firstname and surname are optional profile fields and not considered sensitive.
- A2 Account binding: the mapping from an Auth0 identity to a TUK user (`user.auth0_user_id`). Whoever holds
  it controls that member's logs, photos and profile.
- A3 Integrity of community content: logs, photos, trig records, conditions and photo licensing (`public_ind`).
- A4 Secrets: Auth0 M2M credentials, the webhook shared secret, database credentials, the OpenAI and OS Maps
  keys, and the AWS keys in GitHub Actions.
- A5 Paid quotas: OS Maps tiles, OpenAI tokens, Rekognition calls and SES sending reputation.
- A6 Availability of the shared RDS instance and of the export and cache paths.

## Wanted
- W1 A member changes another member's logs, photos, lists, avatar or profile. Where: S2. Why: A2, A3.
- W2 A route performs an admin action, or returns admin data, without a validated `api:admin` scope. Where: S4. Why: A1, A3.
- W3 Anyone other than the member or an admin reads A1. This includes the chat SQL tool, public user
  routes, exports and logs. Where: S1, S2, S5. Why: data protection duty.
- W4 An Auth0 identity is bound to the wrong TUK user: account linking, admin legacy migration, email
  change, the registration webhook or user merge. Where: S3. Why: account takeover.
- W5 Stored script injection from member content into the SPA, forum or wiki. Where: S6, S7, S8.
  Why: the SPA stores refresh tokens in `localStorage`.
- W6 An anonymous visitor or a member spends a paid quota or gets around a usage limit. Where: S1, S5. Why: A5.
- W7 A secret is exposed through the public repository, logs, CI, a container image or a debug route.
  Where: S9, S3. Why: A4.
- W8 Access to staging data or credentials reaches production. Where: S9. Why: shared RDS.

## Not wanted
- N1 Advisories for dependencies published less than 14 days ago.
  Reason: dependencies are scanned routinely. Source: `SECURITY.md`.
- N2 A third-party client's token is accepted as if it came from the first-party app: `api:write` and
  `api:read-pii` are not enforced per client. Reason: deferred, with a design agreed.
  Source: `docs/auth/THIRD_PARTY_SCOPE_ENFORCEMENT.md`.

## Validation
- V1 A finding names the principal (P1–P7), the request (method, path, headers, body), and the handler path
  to the operation, ending at the check that is missing or wrong.
- V2 An authorisation finding comes with a pytest under `api/tests/` that fails before the fix
  (`make test-db-start`, then `pytest <file>::<test> -xvs`). A query that joins tables needs a test that
  fills every joined table: mocks have hidden broken joins before.
- V3 A claim that depends on Cloudflare, ALB routing, the Auth0 tenant or IAM names the Terraform file
  that decides it, and stays unconfirmed until an owner checks it. Never probe trigpointing.uk or trigpointing.me.
- V4 A cost or availability finding counts only if P1 or P2 can cause it by getting around a limit that exists,
  or if there is no limit on a paid upstream call.
- V5 An SPA script-injection finding names the stored field, the API route that stores it, and the component that renders it.

## Surfaces
### S1 Public API and anonymous routes
- paths: `api/main.py`, `api/api/v1/api.py`, `api/api/v1/endpoints/trigs.py`, `api/api/v1/endpoints/stats.py`, `api/api/v1/endpoints/sitemap.py`, `api/api/v1/endpoints/coordinates.py`, `api/api/v1/endpoints/opengraph.py`, `api/api/v1/endpoints/maps.py`, `api/api/v1/endpoints/tiles.py`, `api/api/v1/endpoints/downloads.py`, `api/api/v1/endpoints/reference.py`, `api/api/v1/endpoints/types.py`, `api/api/v1/endpoints/conditions.py`, `api/api/v1/endpoints/areas.py`, `api/api/v1/endpoints/locations.py`, `api/api/v1/endpoints/experiment.py`, `api/api/v1/endpoints/admin.py`, `api/services/rate_limiter.py`, `api/services/opengraph_service.py`, `api/utils/ip_address.py`, `api/services/tile_usage.py`, `api/services/download_limits.py`, `api/services/export_formats.py`, `api/services/cache_service.py`, `api/crud/**`
- reached by: P1, P2, P3
- input: path and query parameters, filter expressions, bounding boxes, tile coordinates, client IP headers,
  contact-form messages
- note: `admin.py` is listed here only for `POST /v1/admin/contact`, the public contact form; the rest of it is S4.
- note: `/v1/experiment/*` is experimental. Its functional correctness is not guaranteed and it may be
  removed without notice, but it is in scope for security like any other route.
- invariants:
  - I1 Paid OS Maps tiles are fetched only after the usage check passes. Enforced: `api/api/v1/endpoints/tiles.py` (calls `check_limits` before the proxy request). Per-IP counters group an IPv6 client by its /64. Enforced: `api/utils/ip_address.py` `rate_limit_ip_bucket`, `api/services/tile_usage.py` `_ip_key`.
  - I2 Download volume is checked against the per-client limits. Enforced: `api/services/download_limits.py`.
  - I3 CORS allows the SPA origins without credentials. Enforced: `api/main.py` `CORSMiddleware(allow_credentials=False)`.
  - I4 Database errors return a generic message, not the SQL. Enforced: `api/main.py` `database_error_handler`, `global_exception_handler`.
- sinks: SQLAlchemy queries built from filters, the OS Maps upstream, Valkey keys, bulk export, SES (contact
  form), public OpenGraph images in S3

### S2 Member content and profile
- paths: `api/api/v1/endpoints/logs.py`, `api/api/v1/endpoints/photos.py`, `api/api/v1/endpoints/lists.py`, `api/api/v1/endpoints/users.py`, `api/services/image_processor.py`, `api/services/avatar_service.py`, `api/services/s3_service.py`, `api/services/rekognition.py`, `api/services/content_moderation.py`, `api/services/account_deletion_service.py`, `api/services/email_service.py`, `api/services/photo_storage.py`, `api/services/archive_service.py`, `api/services/email_verification.py`, `api/services/cache_invalidator.py`, `api/models/user.py`, `api/crud/tlog.py`, `api/crud/tphoto.py`
- reached by: P1 (reads), P2, P3
- input: log fields and rich text, photo and avatar bytes, photo metadata, list contents, profile and email
  changes, archive-unsubscribe tokens
- invariants:
  - I5 Updating or deleting a log requires `log.user_id == current_user.id`. Enforced: `api/api/v1/endpoints/logs.py` (update and delete handlers).
  - I6 Uploading, patching or deleting a photo requires the parent log to belong to the caller. Enforced: `api/api/v1/endpoints/photos.py` (upload, patch and delete handlers).
  - I7 Uploaded images pass size and JPEG magic-byte checks, and are decoded and resized before they are stored. Enforced: `api/services/image_processor.py` `validate_image`, `process_image`.
  - I8 Admin-only branches in user routes check `has_scope(token, "api:admin")`. Enforced: `api/api/v1/endpoints/users.py`.
  - I9 Draft logs (`tlog.status = 'D'`) and the photos on them are visible only to their owner: public log, photo, user and area routes leave them out, and the uncached `GET /v1/logs/{id}/photos` shows a draft's photos only to its owner. Enforced: `api/models/user.py` `TLOG_NOT_DRAFT`, `api/crud/tphoto.py` `_filtered_photos_query`, `api/api/v1/endpoints/logs.py` `get_log`, `list_photos_for_log`, `api/api/v1/endpoints/photos.py` `get_photo`.
  - I10 A deleted photo, or one on a deleted log or account, stops being public: its S3 objects are tagged `state=deleted`, which the bucket policy denies to public reads, and every derived copy is forgotten (the cached responses that include it, and the OpenGraph images that may show it). Enforced: `api/services/photo_storage.py` `hide_deleted_photos`, `forget_opengraph_cards`; `terraform/common/photo-storage.tf`; cache invalidation in `api/crud/tlog.py` and `api/crud/tphoto.py`.
- sinks: S3 writes and object tags, SES email, Rekognition, row updates and deletes, account deletion, Valkey
  cache invalidation, OpenGraph image deletion

### S3 Authentication and identity binding
- paths: `api/core/security.py`, `api/api/deps.py`, `api/api/v1/endpoints/debug.py`, `api/services/auth0_service.py`, `api/crud/user.py`, `terraform/modules/auth0/**`
- reached by: P2, P3, P5
- input: bearer tokens, the webhook body and `X-Webhook-Secret`
- invariants:
  - I11 Access tokens are accepted only when they are RS256-signed by a key from the custom-domain JWKS, with `aud` equal to `AUTH0_API_AUDIENCE` and `iss` equal to the custom domain. Enforced: `api/core/security.py` `Auth0TokenValidator.validate_auth0_token`.
  - I12 Every authenticated route resolves the user from the validated token. Enforced: `api/api/deps.py` `get_current_user`, `get_current_user_optional`, `require_scopes`.
  - I13 A token's Auth0 identity resolves only to the member whose `auth0_user_id` equals it exactly. Authentication never links an identity by email or name, and one identity maps to at most one member. Enforced: `api/api/deps.py` `get_current_user`, `get_current_user_optional`; unique index `ix_user_auth0_user_id` (migration `c41e8a9d2f6b`).
  - I14 The registration webhook requires the configured shared secret, and fails closed when none is set. Enforced: `api/api/deps.py` `verify_webhook_auth`.
  - I15 The admin web tools accept only Auth0 users with the `api-admin` role. Enforced: `terraform/modules/auth0/actions/alb-admin-only.js.tpl`.
- sinks: direct `user.auth0_user_id` writes in the admin legacy-migration and merge tools, Auth0 Management API user create and update

### S4 Admin API
- paths: `api/api/v1/endpoints/admin.py`, `api/api/v1/endpoints/*_admin.py`, `api/services/ireland_import_service.py`, `api/services/osnet_service.py`, `api/services/cache_invalidator.py`
- reached by: P4 (intended); P1 and P2 if a check is missing. `POST /v1/admin/contact` in `admin.py` is the
  public contact form, reached by P1 and P2 by design (see S1).
- input: trig edits, user search, user merge, migration, account deletion, imports, cache operations
- invariants:
  - I16 Every admin route depends on a called factory: `Depends(require_admin())`, `Depends(ADMIN_SCOPE_DEPENDENCY)` or `Depends(require_scopes("api:admin"))`. `Depends(require_admin)` without the call performs no check. Enforced: `api/api/deps.py` `require_admin`, `require_scopes`.
- sinks: bulk updates and deletes, Auth0 account creation, outgoing email, cache flushes

### S5 Chat agent
- paths: `api/api/v1/endpoints/chat.py`, `api/services/chat/**`
- reached by: P2, P3
- input: chat messages. The generated SQL and tool arguments derive from them.
- invariants:
  - I17 Chat requires a signed-in user. Enforced: `api/api/v1/endpoints/chat.py` `Depends(get_current_user)`.
  - I18 Generated SQL runs only if it is a single read-only statement that cannot return A1. Enforced: `api/services/chat/tools.py` `_validate_sql`.
- sinks: `db.execute(text(sql))` under the API's database role, OpenAI spend

### S6 Web SPA
- paths: `web/src/**`, `web/index.html`, `web/vite.config.ts`
- reached by: P1, P2 (as authors of stored content)
- input: API responses that carry member content, URL parameters
- invariants:
  - I19 Member HTML is rendered only through the sanitiser. Enforced: `web/src/components/ui/RichTextDisplay.tsx` `sanitiseHtml`.
  - I20 The SPA sends tokens only as `Authorization: Bearer` to the API origin. Enforced: `web/src/main.tsx` (Auth0Provider).
- sinks: `dangerouslySetInnerHTML` (including JSON-LD script blocks), token cache in `localStorage`

### S7 Forum (production only)
- paths: `forum/**`
- reached by: P1, P2
- input: posts, private messages, profile fields, OAuth callback parameters
- invariants:
  - I21 Forum sign-in goes through the Auth0 OAuth provider. Enforced: `forum/ext/teasel/auth0/service/provider.php`.
  - I22 The password form signs in founders only, whether or not the password is right. Enforced: `forum/ext/teasel/auth0/event/subscriber.php` (`core.auth_login_session_create_before`).
  - I23 Opening the ACP needs a fresh Auth0 sign-in (`prompt=login`, `max_age=0`, recent `auth_time`) by the same identity, except for founders, who re-enter their password. Enforced: `forum/ext/teasel/auth0/service/provider.php`, `forum/ext/teasel/auth0/event/subscriber.php`.
  - I24 ADMINISTRATORS membership follows the Auth0 roles at every sign-in; founders are never changed. Between sign-ins it can be removed at once with `make forum-deprovision`. Enforced: `forum/ext/teasel/auth0/service/group_sync.php`, `forum/ext/teasel/auth0/console/deprovision.php`.
- sinks: phpBB MySQL, files under the web root, the container cache

### S8 Wiki (production only)
- paths: `wiki/**`
- reached by: P1, P2
- input: wiki edits, OIDC callback
- invariants:
  - I25 Wiki sign-in uses PluggableAuth with OpenID Connect against Auth0, and wiki rights come only from Auth0 groupsync at sign-in. Local password login is off unless the `MW_ENABLE_LOCAL_LOGIN` break-glass switch is set; remember-me tokens and bot passwords are off. Enforced: `wiki/LocalSettings.php`.
- sinks: MediaWiki database, rendered wikitext

### S9 Infrastructure, CI and operations
- paths: `terraform/**`, `Ansible/**`, `.github/workflows/**`, `scripts/**`, `alembic/**`, `Dockerfile`, `forum/Dockerfile`, `wiki/Dockerfile`, `Makefile`, `.githooks/**`
- reached by: P6; P1 through anything published in the public repository
- input: Terraform variables, workflow triggers (push and pull_request on main and develop), migration scripts
- invariants:
  - I26 Both RDS instances accept connections only from the VPC, the bastion and the phpMyAdmin tasks, and neither is publicly accessible. Enforced: `terraform/common/rds-postgres.tf` `aws_security_group.postgres_rds` (PostgreSQL, the API) and `terraform/common/security.tf` `aws_security_group.rds` (MySQL, forum and wiki).
  - I27 The phpMyAdmin, Metabase, Hasura and Valkey admin tools sit behind an ALB `authenticate-oidc` action. Enforced: `terraform/common/phpmyadmin.tf`, `terraform/common/metabase.tf`, `terraform/common/hasura.tf`, `terraform/common/valkey.tf`.
  - I28 AWS deploy credentials are used only in jobs bound to the `staging` or `production` GitHub environment. Enforced: `.github/workflows/ci.yml`.
  - I29 Migrations that change rows log `rowcount` for each statement. Enforced: review rule in `CLAUDE.md`.
- sinks: AWS control plane, the production database, container images, the public git history

## Global invariants
- G1 The API identifies a caller only from a validated Auth0 bearer token. There are no cookie sessions. Enforced: `api/api/deps.py`, `api/main.py` (CORS without credentials).
- G2 A change to the API, the Auth0 configuration or the SPA is applied to both staging and production. Enforced: process (`CLAUDE.md`).
- G3 No secret, Terraform plan or state file is committed. Enforced: process only. `.pre-commit-config.yaml`
  defines gitleaks and `no-terraform-secrets` hooks, but the installed git hook (`.githooks/pre-commit`)
  does not run them, and no CI workflow scans for secrets.
