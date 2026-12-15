# Threat model: Trigpointing.uk platform
<!-- threat-model-format: 1 -->

> **Draft.** Written from a read of the code on 2026-12-10. Statements marked
> `(assumed)` are not shown by the repository and need an owner to confirm them.

## System
Trigpointing.uk is a community site where members log visits to survey trigpoints and upload photos.
It is one public multi-user service on AWS: Cloudflare → ALB → ECS Fargate, with a FastAPI REST API (`api/`),
a React SPA (`web/`), and phpBB (`forum/`) and MediaWiki (`wiki/`) that run in production only. All four use
Auth0 for sign-in. Data lives in RDS PostgreSQL. Valkey caches responses and photos sit in S3 behind a CDN.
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
- Staging and production share one RDS instance, with separate databases and credentials `(assumed)`.
- The repository is public. The SPA caches Auth0 tokens, including refresh tokens, in `localStorage`
  (`web/src/main.tsx`).

## Assets
- A1 Member personal data: email and the Auth0 user ID in the `user` table.
  Firstname and surname are optional profile fields and not considered sensitive.
- A2 Legacy password hashes (`user.cryptpw`). Retired: `/v1/legacy/login` was removed and migration
  `d8b2f0e7a913` drops the column. Kept here so the numbering stays stable.
- A3 Account binding: the mapping from an Auth0 identity to a TUK user (`user.auth0_user_id`). Whoever holds
  it controls that member's logs, photos and profile.
- A4 Integrity of community content: logs, photos, trig records, conditions and photo licensing (`public_ind`).
- A5 Secrets: Auth0 M2M credentials, the webhook shared secret, database credentials, the OpenAI and OS Maps
  keys, and the AWS keys in GitHub Actions.
- A6 Paid quotas: OS Maps tiles, OpenAI tokens, Rekognition calls and SES sending reputation.
- A7 Availability of the shared RDS instance and of the export and cache paths.

## Wanted
- W1 A member changes another member's logs, photos, lists, avatar or profile. Where: S2. Why: A3, A4. `(assumed)`
- W2 A route performs an admin action, or returns admin data, without a validated `api:admin` scope. Where: S4. Why: A1, A4. `(assumed)`
- W3 Anyone other than the member or an admin reads A1 or A2. This includes the chat SQL tool, public user
  routes, exports and logs. Where: S1, S2, S5. Why: data protection duty. `(assumed)`
- W4 An Auth0 identity is bound to the wrong TUK user: account linking, admin legacy migration, email
  change, the registration webhook or user merge. Where: S3. Why: account takeover. `(assumed)`
- W5 Stored script injection from member content into the SPA, forum or wiki. Where: S6, S7, S8.
  Why: the SPA stores refresh tokens in `localStorage`. `(assumed)`
- W6 An anonymous visitor or a member spends a paid quota or gets around a usage limit. Where: S1, S5. Why: A6. `(assumed)`
- W7 A secret is exposed through the public repository, logs, CI, a container image or a debug route.
  Where: S9, S3. Why: A5. `(assumed)`
- W8 Access to staging data or credentials reaches production. Where: S9. Why: shared RDS. `(assumed)`

## Not wanted
- N1 Advisories for dependencies published less than 14 days ago.
  Reason: dependencies are scanned routinely. Source: `SECURITY.md`.
- N2 A third-party client's token is accepted as if it came from the first-party app: `api:write` and
  `api:read-pii` are not enforced per client. Reason: deferred, with a design agreed.
  Source: `docs/auth/THIRD_PARTY_SCOPE_ENFORCEMENT.md`.
- N3 Weakness of the legacy password hash scheme itself. Reason: the scheme and its hashes have been
  removed; nothing verifies a local password any more.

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
- paths: `api/main.py`, `api/api/v1/api.py`, `api/api/v1/endpoints/trigs.py`, `api/api/v1/endpoints/stats.py`, `api/api/v1/endpoints/sitemap.py`, `api/api/v1/endpoints/coordinates.py`, `api/api/v1/endpoints/opengraph.py`, `api/api/v1/endpoints/maps.py`, `api/api/v1/endpoints/tiles.py`, `api/api/v1/endpoints/downloads.py`, `api/api/v1/endpoints/reference.py`, `api/api/v1/endpoints/types.py`, `api/api/v1/endpoints/conditions.py`, `api/api/v1/endpoints/areas.py`, `api/api/v1/endpoints/locations.py`, `api/services/tile_usage.py`, `api/services/download_limits.py`, `api/services/export_formats.py`, `api/services/cache_service.py`, `api/crud/**`
- reached by: P1, P2, P3
- input: path and query parameters, filter expressions, bounding boxes, tile coordinates, client IP headers
- invariants:
  - I1 Paid OS Maps tiles are fetched only after the usage check passes. Enforced: `api/api/v1/endpoints/tiles.py` (calls `check_limits` before the proxy request).
  - I2 Download volume is checked against the per-client limits. Enforced: `api/services/download_limits.py`.
  - I3 CORS allows the SPA origins without credentials. Enforced: `api/main.py` `CORSMiddleware(allow_credentials=False)`.
  - I4 Database errors return a generic message, not the SQL. Enforced: `api/main.py` `database_error_handler`, `global_exception_handler`.
- sinks: SQLAlchemy queries built from filters, the OS Maps upstream, Valkey keys, bulk export

### S2 Member content and profile
- paths: `api/api/v1/endpoints/logs.py`, `api/api/v1/endpoints/photos.py`, `api/api/v1/endpoints/lists.py`, `api/api/v1/endpoints/users.py`, `api/services/image_processor.py`, `api/services/avatar_service.py`, `api/services/s3_service.py`, `api/services/rekognition.py`, `api/services/content_moderation.py`, `api/services/account_deletion_service.py`, `api/services/email_service.py`
- reached by: P1 (reads), P2, P3
- input: log fields and rich text, photo and avatar bytes, photo metadata, list contents, profile and email changes
- invariants:
  - I5 Updating or deleting a log requires `log.user_id == current_user.id`. Enforced: `api/api/v1/endpoints/logs.py` (update and delete handlers).
  - I6 Uploading, patching or deleting a photo requires the parent log to belong to the caller. Enforced: `api/api/v1/endpoints/photos.py` (upload, patch and delete handlers).
  - I7 Uploaded images pass size and JPEG magic-byte checks, and are decoded and resized before they are stored. Enforced: `api/services/image_processor.py` `validate_image`, `process_image`.
  - I8 Admin-only branches in user routes check `has_scope(token, "api:admin")`. Enforced: `api/api/v1/endpoints/users.py`.
- sinks: S3 writes, SES email, Rekognition, row updates and deletes, account deletion

### S3 Authentication and identity binding
- paths: `api/core/security.py`, `api/api/deps.py`, `api/api/v1/endpoints/legacy.py`, `api/api/v1/endpoints/debug.py`, `api/services/auth0_service.py`, `api/crud/user.py`, `terraform/modules/auth0/**`
- reached by: P2, P3, P5
- input: bearer tokens, the webhook body and `X-Webhook-Secret`
- invariants:
  - I9 Access tokens are accepted only when they are RS256-signed by a key from the custom-domain JWKS, with `aud` equal to `AUTH0_API_AUDIENCE` and `iss` equal to the custom domain. Enforced: `api/core/security.py` `Auth0TokenValidator.validate_auth0_token`.
  - I10 Every authenticated route resolves the user from the validated token. Enforced: `api/api/deps.py` `get_current_user`, `get_current_user_optional`, `require_scopes`.
  - I10a A token's Auth0 identity resolves only to the member whose `auth0_user_id` equals it exactly. Authentication never links an identity by email or name, and one identity maps to at most one member. Enforced: `api/api/deps.py` `get_current_user`, `get_current_user_optional`; unique index `ix_user_auth0_user_id` (migration `c41e8a9d2f6b`).
  - I11 The registration webhook requires the configured shared secret, and fails closed when none is set. Enforced: `api/api/deps.py` `verify_webhook_auth`.
  - I12 The admin web tools accept only Auth0 users with the `api-admin` role. Enforced: `terraform/modules/auth0/actions/alb-admin-only.js.tpl`.
- sinks: direct `user.auth0_user_id` writes in the admin legacy-migration and merge tools, Auth0 Management API user create and update

### S4 Admin API
- paths: `api/api/v1/endpoints/admin.py`, `api/api/v1/endpoints/*_admin.py`, `api/api/v1/endpoints/legacy.py`, `api/services/ireland_import_service.py`, `api/services/osnet_service.py`, `api/services/cache_invalidator.py`
- reached by: P4 (intended); P1 and P2 if a check is missing
- input: trig edits, user search, user merge, migration, account deletion, imports, cache operations
- invariants:
  - I13 Every admin route depends on a called factory: `Depends(require_admin())`, `Depends(ADMIN_SCOPE_DEPENDENCY)` or `Depends(require_scopes("api:admin"))`. `Depends(require_admin)` without the call performs no check. Enforced: `api/api/deps.py` `require_admin`, `require_scopes`.
- sinks: bulk updates and deletes, Auth0 account creation, outgoing email, cache flushes

### S5 Chat agent
- paths: `api/api/v1/endpoints/chat.py`, `api/services/chat/**`
- reached by: P2, P3
- input: chat messages. The generated SQL and tool arguments derive from them.
- invariants:
  - I14 Chat requires a signed-in user. Enforced: `api/api/v1/endpoints/chat.py` `Depends(get_current_user)`.
  - I15 Generated SQL runs only if it is a single read-only statement that cannot return A1 or A2. Enforced: `api/services/chat/tools.py` `_validate_sql`.
- sinks: `db.execute(text(sql))` under the API's database role, OpenAI spend

### S6 Web SPA
- paths: `web/src/**`, `web/index.html`, `web/vite.config.ts`
- reached by: P1, P2 (as authors of stored content)
- input: API responses that carry member content, URL parameters
- invariants:
  - I16 Member HTML is rendered only through the sanitiser. Enforced: `web/src/components/ui/RichTextDisplay.tsx` `sanitiseHtml`.
  - I17 The SPA sends tokens only as `Authorization: Bearer` to the API origin. Enforced: `web/src/main.tsx` (Auth0Provider).
- sinks: `dangerouslySetInnerHTML` (including JSON-LD script blocks), token cache in `localStorage`

### S7 Forum (production only)
- paths: `forum/**`
- reached by: P1, P2
- input: posts, private messages, profile fields, OAuth callback parameters
- invariants:
  - I18 Forum sign-in goes through the Auth0 OAuth provider. Enforced: `forum/ext/teasel/auth0/service/provider.php`.
- sinks: phpBB MySQL, files under the web root, the container cache

### S8 Wiki (production only)
- paths: `wiki/**`
- reached by: P1, P2
- input: wiki edits, OIDC callback
- invariants:
  - I19 Wiki sign-in uses PluggableAuth with OpenID Connect against Auth0, and re-authenticates each time. Enforced: `wiki/LocalSettings.php` (`$wgOpenIDConnect_ForceReauth`).
- sinks: MediaWiki database, rendered wikitext

### S9 Infrastructure, CI and operations
- paths: `terraform/**`, `Ansible/**`, `.github/workflows/**`, `scripts/**`, `alembic/**`, `Dockerfile`, `forum/Dockerfile`, `wiki/Dockerfile`, `Makefile`, `.githooks/**`
- reached by: P6; P1 through anything published in the public repository
- input: Terraform variables, workflow triggers (push and pull_request on main and develop), migration scripts
- invariants:
  - I20 RDS accepts connections only from the VPC, the bastion and the phpMyAdmin tasks. Enforced: `terraform/common/security.tf` `aws_security_group.rds`.
  - I21 The phpMyAdmin, Metabase, Hasura and Valkey admin tools sit behind an ALB `authenticate-oidc` action. Enforced: `terraform/common/phpmyadmin.tf`, `terraform/common/metabase.tf`, `terraform/common/hasura.tf`, `terraform/common/valkey.tf`.
  - I22 AWS deploy credentials are used only in jobs bound to the `staging` or `production` GitHub environment. Enforced: `.github/workflows/ci.yml`.
  - I23 Migrations that change rows log `rowcount` for each statement. Enforced: review rule in `CLAUDE.md`.
- sinks: AWS control plane, the production database, container images, the public git history

## Global invariants
- G1 The API identifies a caller only from a validated Auth0 bearer token. There are no cookie sessions. Enforced: `api/api/deps.py`, `api/main.py` (CORS without credentials).
- G2 A change to the API, the Auth0 configuration or the SPA is applied to both staging and production. Enforced: process (`CLAUDE.md`).
- G3 No secret, Terraform plan or state file is committed. Enforced: process; `.pre-commit-config.yaml`.
