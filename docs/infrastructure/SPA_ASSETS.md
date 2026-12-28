# SPA assets across deployments

Vite gives each JS and CSS file a name containing a hash, and almost every name
changes with each build. A container image holds only its own build's files, so
two groups of visitors ask for files their container doesn't have:

- people whose tab was opened before the deployment
- anyone who loads a page during a rollout, when the old and new containers
  share traffic and can receive each other's requests

## How it works

1. `web-build.yml` copies the hashed files to
   `s3://trigpointing-spa-assets-<environment>/assets/` before it publishes the
   image. It also copies the outgoing build again, so the 90-day expiry runs
   from when a build was replaced.
2. nginx serves its own files, and falls back to the bucket for hashed JS and
   CSS that it doesn't have (`@asset_archive` in `web/nginx.conf`). A file that
   is in neither place gets an uncacheable 404.
3. If a chunk still can't be loaded, `web/src/lib/lazyWithReload.ts` reloads the
   page, at most once every five minutes per tab, and only if the site responds.
   If the visitor moved on before that check failed, it runs again the next time
   they open the page.
4. After the rollout, `scripts/purge_spa_cache.sh` purges the unhashed files
   from Cloudflare. Hashed files are never purged.

The bucket is private. Its policy allows reads from the NAT instance's Elastic
IP, which is how the containers reach S3, and from the VPC. If that address
changes, apply `terraform/staging` and `terraform/production` again.

## Checking it

Find a file that only an older build has, then request it. It should return 200:

    aws s3api list-objects-v2 --bucket trigpointing-spa-assets-production \
      --prefix assets/index- --query 'Contents[].[LastModified,Key]' --output text
    curl -sI https://trigpointing.uk/assets/<file>

If older files return 404 but are in the bucket, look for upstream errors in
the `/aws/ecs/trigpointing-spa-<environment>` log group, then compare the bucket
policy with the NAT address.
