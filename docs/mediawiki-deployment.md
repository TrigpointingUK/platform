# MediaWiki Deployment Guide

How the wiki at `wiki.trigpointing.uk` is built, configured and run.

## Overview

MediaWiki runs as a single ECS Fargate service in the `common` Terraform stack. It runs in **production only**: there is no staging wiki. In brief:

- A custom image built from [wiki/](../wiki/) on the official `mediawiki` base image, with `LocalSettings.php` built in
- Secrets passed to the container as environment variables from AWS Secrets Manager
- The `mediawiki` schema on the shared RDS MySQL instance
- File uploads on a dedicated EFS file system, mounted at `/var/www/html/images`
- Object cache, parser cache, sessions and job queue in the self-managed Valkey service
- Sign-in through Auth0, using the PluggableAuth and OpenID Connect extensions
- Cloudflare in front, then the shared ALB

## Architecture

```
Cloudflare (wiki.trigpointing.uk, proxied)
  │  cache rule + Managed Challenge for logged-out history pages
  ↓ HTTPS
AWS ALB (listener rule priority 124, host header wiki.trigpointing.uk)
  ↓ HTTP :80
ECS Fargate service trigpointing-mediawiki-common (private subnets)
  └─ trigpointing-mediawiki container (Apache + mod_php)
       ├─ LocalSettings.php (baked into the image)
       ├─ env from Secrets Manager (DB credentials, keys, OIDC, SMTP)
       ├─ /var/www/html/images ← EFS mediawiki-efs
       ├─ RDS MySQL (trigpointing-db, schema mediawiki)
       ├─ Valkey (valkey.trigpointing.local:6379)
       └─ SES SMTP (email-smtp.eu-west-1.amazonaws.com:587)
```

## Components

### 1. Docker image

- **Source**: [wiki/Dockerfile](../wiki/Dockerfile), built on a pinned `mediawiki:<version>` point release
- **Registry**: `ghcr.io/trigpointinguk/platform/wiki`
- **Tags**: the branch name (`develop`, `main`), `<branch>-<sha7>`, and `latest` for `main`. The ECS task runs `:main`.
- **Build**: [.github/workflows/mediawiki-build.yml](../.github/workflows/mediawiki-build.yml) runs on pushes to `develop` or `main` that touch `wiki/**`
- **Extensions cloned into the image** (all from Wikimedia Gerrit, on the `REL1_xx` branch matching the base image): PluggableAuth, OpenIDConnect, ChangeAuthor, MobileFrontend. Cite, SyntaxHighlight_GeSHi, VisualEditor and WikiEditor come bundled with MediaWiki.
- **Composer**: [wiki/composer.local.json](../wiki/composer.local.json) adds the `jumbojett/openid-connect-php` client
- **Also in the image**: the Apache config ([apache-shorturl-root.conf](../wiki/apache-shorturl-root.conf) for root-level short URLs, [apache-performance.conf](../wiki/apache-performance.conf) for worker sizing), the homepage video assets in `trig-assets/`, the `deprovisionAuth0User` maintenance script and `robots.txt`
- **Removed from the image**: the web installer (`mw-config/`). Run schema upgrades with `maintenance/run.php update` instead.

### 2. Configuration and secrets

[wiki/LocalSettings.php](../wiki/LocalSettings.php) is in the repository and baked into the image. It holds no secrets: it reads them with `getenv()`. To change any setting, edit the file and deploy (see [Deploying changes](#deploying-changes)).

ECS injects two Secrets Manager secrets as environment variables ([terraform/modules/mediawiki/main.tf](../terraform/modules/mediawiki/main.tf)):

| Secret | Keys | Managed by |
|---|---|---|
| `trigpointing-mediawiki-credentials` | `host`, `dbname`, `username`, `password` → `MEDIAWIKI_DB_*` | [terraform/mysql/](../terraform/mysql/) (generated) |
| `trigpointing-mediawiki-app-secrets` | `MW_SITENAME`, `MW_SERVER`, `MW_SECRET_KEY`, `MW_UPGRADE_KEY`, `CACHE_TLS`, `MW_ENABLE_LOCAL_LOGIN`, `OIDC_PROVIDER_URL`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_REDIRECT_URI`, `SMTP_USERNAME`, `SMTP_PASSWORD` | [terraform/common/mediawiki.tf](../terraform/common/mediawiki.tf) creates it with placeholder values and then ignores changes, so the real values are set by hand |

Plain environment variables in the task definition: `AWS_REGION`, `CACHE_HOST` and `CACHE_PORT`.

Notes on particular keys:

- `MW_SECRET_KEY` and `MW_UPGRADE_KEY`: `LocalSettings.php` **refuses to start** (HTTP 503, "Wiki configuration error.") if either is missing, shorter than 16 characters, or still begins with the Terraform placeholder `CHANGE-ME`.
- `CACHE_TLS`: must be `false`, because the self-managed Valkey service doesn't use TLS. `LocalSettings.php` defaults to `true` if it is unset.
- `MW_ENABLE_LOCAL_LOGIN`: a break-glass switch for local password login. Keep it `false`. While it's off, all sign-ins go through Auth0.
- `OIDC_REDIRECT_URI`: must match the wiki callback that Auth0 allows, `https://wiki.trigpointing.uk/Special:PluggableAuthLogin` ([terraform/production/auth0.tf](../terraform/production/auth0.tf)).
- `SMTP_USERNAME` / `SMTP_PASSWORD`: from the `mediawiki_smtp_username` / `mediawiki_smtp_password` outputs of `terraform/common` (SES SMTP user `smtp-mediawiki`; see [SES_SMTP_SETUP.md](SES_SMTP_SETUP.md)).
- Optional, not set in the task definition: `MW_HOME_HLS_URL`, `MW_HOME_HLS_POSTER_URL` and `MW_HOME_VIDEO_HOSTS` for the `<trigvideo>` homepage player. `MEDIAWIKI_DB_PREFIX` is also optional.

### 3. ECS service

- **Cluster / service / task family**: `trigpointing-cluster` / `trigpointing-mediawiki-common` / `trigpointing-mediawiki-common`
- **Size**: 512 CPU (0.5 vCPU), 1024 MB. Apache prefork is capped at 12 workers to match ([apache-performance.conf](../wiki/apache-performance.conf)). Change both together.
- **Autoscaling**: 1–3 tasks, with targets of 70% CPU and 80% memory
- **Network**: private subnets, no public IP, security group `trigpointing-mediawiki-ecs-tasks-sg`
- **ECS Exec**: enabled
- **Container health check**: `curl http://localhost/robots.txt`, to check that Apache is alive
- **Terraform**: [terraform/common/mediawiki.tf](../terraform/common/mediawiki.tf) and [terraform/modules/mediawiki/](../terraform/modules/mediawiki/)

### 4. Database

- **Instance**: the shared RDS MySQL 8.4 instance `trigpointing-db` (also used by phpBB). The API uses the separate Postgres instance.
- **Schema / user**: `mediawiki` / `mediawiki_user`, with full rights on that schema. The `backups` user has read-only access.
- **Created by**: [terraform/mysql/rds-schemas.tf](../terraform/mysql/rds-schemas.tf)
- **Backups**: RDS automated backups, 7-day retention, 03:00–04:00 UTC

### 5. Upload storage (EFS)

- **File system**: `mediawiki-efs`, dedicated to the wiki and separate from phpBB's
- **Mount**: `/var/www/html/images`, through an access point rooted at `/mediawiki` that writes as `www-data` (uid/gid 33), with transit encryption and IAM authorisation
- **Features**: encrypted at rest; files move to Infrequent Access after 30 days
- **Access**: NFS from the MediaWiki tasks and the bastion only (`efs-mediawiki-sg`)
- **Backups**: none configured in Terraform. Consider enabling AWS Backup for `mediawiki-efs`.
- **Terraform**: [terraform/common/efs.tf](../terraform/common/efs.tf)

Uploads moved from S3 to EFS in October 2025 (`87da1cea`), and the unused `mediawiki-aws-s3` extension was removed from the image in December 2026.

### 6. Cache (Valkey)

- **Service**: the self-managed Valkey ECS service in `terraform/common` ([valkey.tf](../terraform/common/valkey.tf), [modules/valkey/](../terraform/modules/valkey/)). It persists to its own EFS, uses `allkeys-lru` eviction with a 250 MB limit, and has no TLS.
- **Endpoint**: `valkey.trigpointing.local:6379`, through Cloud Map service discovery
- **Used for**: the main object cache, parser cache, sessions (24-hour expiry, renewed by activity) and the job queue. If `CACHE_HOST` is empty, `LocalSettings.php` uses the database instead.
- The ElastiCache Serverless configuration in [elasticache-valkey.tf](../terraform/common/elasticache-valkey.tf) is commented out and not in use.

### 7. Load balancer

- **Target group**: `trigpointing-mediawiki-ecs-tg`
- **Health check**: `GET /api.php?action=query&meta=siteinfo&format=json`, expecting 200. The check is lenient (every 30 s, 5 failures allowed), so a task that is only busy during a crawler burst isn't replaced. The service gives new tasks a 180 s grace period.
- **Listener rule**: priority 124, host header `wiki.trigpointing.uk`

### 8. Cloudflare

- **DNS**: proxied CNAME `wiki` → ALB ([terraform/common/cloudflare.tf](../terraform/common/cloudflare.tf))
- **Redirects**: `trigpointing.uk/w/*` and `trigpointing.uk/wiki/*` redirect with a 301 to the wiki subdomain (bulk redirect list `wiki_redirects`)
- **Crawler handling**: for logged-out visitors, RecentChanges, logs, histories, diffs and old revisions are cached briefly when they carry only MediaWiki's own parameters. With any other parameter they get a Managed Challenge. Logged-in members bypass both. See [terraform/production/wiki_edge.tf](../terraform/production/wiki_edge.tf) and [cache_rules.tf](../terraform/production/cache_rules.tf).
- The zone's WAF IP allowlist is in a git-ignored `terraform/production/waf.auto.tfvars`. You need a copy of it to apply `terraform/production`.

### 9. Authentication (Auth0)

- **Client**: the wiki application in the Auth0 module (`enable_wiki = true` in [terraform/production/auth0.tf](../terraform/production/auth0.tf))
- **Sign-in**: PluggableAuth + OpenIDConnect, with the Auth0 `nickname` as the username. New accounts are created automatically on first sign-in. An existing local account is linked only through an Auth0-verified email address, never by name.
- **Rights**: groupsync maps the `https://trigpointing.uk/roles` claim (`wiki-admin` or `api-admin`) to `sysop` at each sign-in. Rights can't be managed locally (the `bureaucrat` group and `userrights` are removed).
- **Sessions**: no "keep me logged in" and no bot passwords. `ForceReauth` is off, so an existing Auth0 session signs the member in without asking for a password again.
- **Removing access**: changes in Auth0 don't end live wiki sessions. Follow [runbooks/wiki-deprovision.md](runbooks/wiki-deprovision.md) (`make wiki-deprovision SUB='auth0|…'`).
- **Permissions**: anonymous visitors can read only. Signed-in members can edit. The `Book` namespace is restricted to sysops; any signed-in member can edit `Archive`.

## Deploying changes

1. Change files under `wiki/` and commit to `develop`. The workflow builds and pushes the `:develop` image but **does not deploy it**, because there is no staging wiki.
2. Merge `develop` → `main`. The workflow builds `:main` and runs `aws ecs update-service --force-new-deployment` on `trigpointing-mediawiki-common`.

`make ci` doesn't build the wiki image. Before pushing a Dockerfile or Composer change, check that the image builds:

```bash
cd wiki && docker build -t tuk-wiki-test .
```

The image can't serve pages locally without a database, Valkey and real keys, because `LocalSettings.php` stops on placeholder keys.

## Maintenance

### Changing a secret

Edit the relevant key in `trigpointing-mediawiki-app-secrets` (AWS console or `aws secretsmanager put-secret-value` with the full JSON), then start a new deployment so the tasks pick up the change:

```bash
aws ecs update-service --region eu-west-1 \
  --cluster trigpointing-cluster \
  --service trigpointing-mediawiki-common \
  --force-new-deployment
```

### Upgrading MediaWiki

1. Change the `FROM mediawiki:<version>` tag and the `REL1_xx` branch of each cloned extension in [wiki/Dockerfile](../wiki/Dockerfile).
2. Build locally, then deploy through `develop` → `main`.
3. Run the schema update in the new task:

   ```bash
   make ecs-exec-mediawiki
   # then, inside the container:
   php maintenance/run.php update --quick
   ```

### Shell, database and maintenance scripts

- `make ecs-exec-mediawiki` opens a shell in the running task (`/var/www/html`).
- Run maintenance scripts from there with `php maintenance/run.php <script>`. For example, `php maintenance/run.php sql` gives a SQL prompt on the wiki database, using the task's own credentials.
- `make wiki-deprovision SUB='auth0|…' [DRY_RUN=1]` ends a user's sessions and removes their Auth0-managed groups.

### Scaling

Autoscaling handles load within 1–3 tasks. To change the size of each task, edit `cpu` / `memory` in [terraform/common/mediawiki.tf](../terraform/common/mediawiki.tf) and `MaxRequestWorkers` in [apache-performance.conf](../wiki/apache-performance.conf) together. Terraform ignores changes to `desired_count`, so a manual override lasts until autoscaling changes it:

```bash
aws ecs update-service --region eu-west-1 \
  --cluster trigpointing-cluster \
  --service trigpointing-mediawiki-common \
  --desired-count 2
```

### Logs

```bash
aws logs tail /aws/ecs/trigpointing-mediawiki-common --follow
```

Logs are kept for 7 days. `LocalSettings.php` logs only errors, to keep CloudWatch ingestion low. The commented-out debug settings near the top of the file are for short-term troubleshooting.

## Building from scratch

1. `terraform/mysql`: creates the `mediawiki` schema, `mediawiki_user` and the `trigpointing-mediawiki-credentials` secret. Put that secret's ARN in `mediawiki_db_credentials_arn` in `terraform/common/terraform.tfvars`.
2. `terraform/common`: creates the ECS service, task definition, security groups, target group and listener rule, EFS, SES SMTP user, Cloudflare DNS and the app secret with placeholders.
3. Fill in `trigpointing-mediawiki-app-secrets` with real values: random keys, Auth0 wiki client details, SMTP credentials from the Terraform outputs, and `CACHE_TLS=false`.
4. `terraform/production`: Auth0 wiki client and roles, Cloudflare edge rules.
5. Push to `main` to build and deploy the image, then run `maintenance/run.php update` as above. If you're importing an existing wiki database instead, load it into the `mediawiki` schema first.

## Troubleshooting

### "Wiki configuration error." / HTTP 503 on every page
`MW_SECRET_KEY` or `MW_UPGRADE_KEY` is missing, too short, or still a placeholder. The CloudWatch log names which one. Fix the app secret and redeploy.

### Tasks keep being replaced
Check the ALB target health and the service events (`aws ecs describe-services ...`). The usual cause has been crawler bursts saturating Apache. Check the Cloudflare edge rules before increasing the worker count.

### Database connection errors
Check that `trigpointing-db` is running, that the RDS security group still allows 3306 from `trigpointing-mediawiki-ecs-tasks-sg`, and that the credentials secret matches the MySQL user.

### Sign-in fails or loops
Check that `OIDC_REDIRECT_URI` matches the Auth0 allowed callback, and that `OIDC_PROVIDER_URL` / `OIDC_CLIENT_ID` / `OIDC_CLIENT_SECRET` match the wiki client in Auth0. To see more detail, enable the `PluggableAuth` / `OpenIDConnect` debug log groups in `LocalSettings.php` for a short while.

## References

- [docs/wiki/README.md](wiki/README.md): short summary of the image
- [docs/runbooks/wiki-deprovision.md](runbooks/wiki-deprovision.md)
- [MediaWiki Docker official image](https://hub.docker.com/_/mediawiki)
- [Extension:PluggableAuth](https://www.mediawiki.org/wiki/Extension:PluggableAuth)
- [Extension:OpenIDConnect](https://www.mediawiki.org/wiki/Extension:OpenIDConnect)
