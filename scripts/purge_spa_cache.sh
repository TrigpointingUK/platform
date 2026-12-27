#!/usr/bin/env bash
# Purge the SPA's unhashed files (icons, buildInfo.json, ...) from Cloudflare.
#
# Usage: purge_spa_cache.sh https://trigpointing.uk < paths
#   paths: one per line, each starting with "/"
# Needs CLOUDFLARE_API_TOKEN and CLOUDFLARE_ZONE_ID in the environment.
#
# Hashed files under /assets/ never change, so they are never purged: cached
# copies keep serving visitors who still have an older version open.
set -euo pipefail

origin=${1:?usage: purge_spa_cache.sh ORIGIN < paths}
: "${CLOUDFLARE_API_TOKEN:?}" "${CLOUDFLARE_ZONE_ID:?}"

# Cloudflare limits the number of URLs in one request.
batches=$(jq -Rnc --arg origin "$origin" '
  [inputs | select(startswith("/") and (startswith("/assets/") | not)) | $origin + .] as $urls
  | range(0; $urls | length; 30) as $start
  | {files: $urls[$start:$start + 30]}')

if [ -z "$batches" ]; then
  echo "No paths to purge" >&2
  exit 1
fi

while IFS= read -r body; do
  response=$(curl -sS --max-time 30 --retry 3 -X POST \
    "https://api.cloudflare.com/client/v4/zones/${CLOUDFLARE_ZONE_ID}/purge_cache" \
    -H "Authorization: Bearer ${CLOUDFLARE_API_TOKEN}" \
    -H "Content-Type: application/json" \
    -d "$body")
  if ! jq -e '.success == true' <<<"$response" >/dev/null; then
    echo "Cloudflare purge failed: $response" >&2
    exit 1
  fi
  echo "Purged $(jq '.files | length' <<<"$body") files"
done <<<"$batches"
