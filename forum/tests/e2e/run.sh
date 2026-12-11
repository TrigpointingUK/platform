#!/usr/bin/env bash
# End-to-end tests for the forum's Auth0 sign-in, using the real forum image.
#
# Builds the image from this checkout, installs a throwaway phpBB on MySQL,
# runs a fake Auth0 on this machine and drives every sign-in route over HTTP:
# Auth0 sign-in and first-time linking, login CSRF and code injection, the
# founders-only break-glass form, ACP re-authentication and role sync.
# Nothing touches AWS, Auth0 or the live forum.
#
# Needs docker, openssl and python3 with requests.
# Usage: forum/tests/e2e/run.sh        KEEP=1 leaves the stack running afterwards
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
FORUM_DIR=$(cd "$HERE/../.." && pwd)
FORUM_PORT=${FORUM_PORT:-8081}
AUTH_PORT=${AUTH_PORT:-8443}
PREFIX=tuk-forum-e2e
NET=$PREFIX-net
MYSQL=$PREFIX-mysql
FORUM=$PREFIX-forum
IMAGE=$PREFIX:latest
WORK=$(mktemp -d "${TMPDIR:-/tmp}/$PREFIX.XXXXXX")
AUTH_PID=

# Characters that broke the old config.php quoting
export DB_PASS="e2e'pass\\word\"x"
CLIENT_ID=e2e-forum-client
CLIENT_SECRET=$(openssl rand -hex 24)
CALLBACK="https://forum.test/ucp.php?mode=login&login=external&oauth_service=auth.provider.oauth.service.auth0"

cleanup() {
    local status=$?
    if [ "${KEEP:-0}" = 1 ]; then
        echo "KEEP=1: left $FORUM, $MYSQL, fake Auth0 (pid $AUTH_PID) and $WORK running"
        return
    fi
    [ -n "$AUTH_PID" ] && kill "$AUTH_PID" 2>/dev/null || true
    docker rm -f "$FORUM" "$MYSQL" >/dev/null 2>&1 || true
    docker network rm "$NET" >/dev/null 2>&1 || true
    rm -rf "$WORK"
    exit "$status"
}
trap cleanup EXIT

step() { printf '\n== %s\n' "$*"; }

# wait_for SECONDS DESCRIPTION COMMAND...: retry COMMAND once a second, fail after SECONDS
wait_for() {
    local seconds=$1 what=$2
    shift 2
    for _ in $(seq 1 "$seconds"); do
        "$@" >/dev/null 2>&1 && return 0
        sleep 1
    done
    echo "FAIL: timed out waiting for $what"
    exit 1
}

step "Certificates for the fake Auth0 (throwaway, never committed)"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=TUK forum e2e CA" \
    -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -addext "subjectKeyIdentifier=hash" \
    -keyout "$WORK/ca.key" -out "$WORK/ca.crt" 2>/dev/null
openssl req -newkey rsa:2048 -nodes -subj "/CN=auth.test" -keyout "$WORK/auth.key" -out "$WORK/auth.csr" 2>/dev/null
cat > "$WORK/auth.ext" <<'EXT'
subjectAltName=DNS:auth.test,IP:127.0.0.1
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EXT
openssl x509 -req -in "$WORK/auth.csr" -CA "$WORK/ca.crt" -CAkey "$WORK/ca.key" -CAcreateserial \
    -days 1 -extfile "$WORK/auth.ext" -out "$WORK/auth.crt" 2>/dev/null

step "Docker network, MySQL and the forum image"
docker rm -f "$FORUM" "$MYSQL" >/dev/null 2>&1 || true
docker network rm "$NET" >/dev/null 2>&1 || true
docker network create "$NET" >/dev/null
ROOT_PASS=$(openssl rand -hex 16)
docker run -d --name "$MYSQL" --network "$NET" \
    -e MYSQL_ROOT_PASSWORD="$ROOT_PASS" -e MYSQL_DATABASE=phpbb \
    mysql:8.0 >/dev/null
docker build -q -t "$IMAGE" "$FORUM_DIR" >/dev/null

mysql_ready() { docker logs "$MYSQL" 2>&1 | grep -q "port: 3306  MySQL Community Server"; }
wait_for 180 "MySQL" mysql_ready

# The mysql image's entrypoint cannot quote this password, so create the user here
python3 - <<'PY' | docker exec -i -e MYSQL_PWD="$ROOT_PASS" "$MYSQL" mysql -uroot
import os
password = os.environ["DB_PASS"].replace("\\", "\\\\").replace("'", "\\'")
print(f"CREATE USER 'phpbb'@'%' IDENTIFIED BY '{password}';")
print("GRANT ALL ON phpbb.* TO 'phpbb'@'%';")
PY

step "Install phpBB with the teasel/auth0 extension"
python3 - "$WORK/install-config.yml" <<'PY'
import json, os, sys
password = json.dumps(os.environ["DB_PASS"])
open(sys.argv[1], "w").write(f"""installer:
    admin:
        name: TeaselAdmin
        password: Founder-pass-1
        email: founder@example.org
    board:
        lang: en
        name: TUK forum e2e
        description: Throwaway board for end-to-end tests
    database:
        dbms: mysqli
        dbhost: tuk-forum-e2e-mysql
        dbport: ~
        dbuser: phpbb
        dbpasswd: {password}
        dbname: phpbb
        table_prefix: phpbb_
    email:
        enabled: false
        smtp_delivery: ~
        smtp_host: ~
        smtp_port: ~
        smtp_auth: ~
        smtp_user: ~
        smtp_pass: ~
    server:
        cookie_secure: true
        server_protocol: https://
        force_server_vars: false
        server_name: forum.test
        server_port: 443
        script_path: /
    extensions: ['teasel/auth0']
""")
PY
docker run --rm --network "$NET" -v "$WORK/install-config.yml:/work/install-config.yml:ro" \
    --entrypoint php "$IMAGE" install/phpbbcli.php install /work/install-config.yml >"$WORK/install.log" 2>&1 || true
# The installer exits 0 even when it fails, so check its work
if ! docker exec -e MYSQL_PWD="$DB_PASS" "$MYSQL" mysql -uphpbb phpbb -e 'SELECT 1 FROM phpbb_ext' >/dev/null 2>&1; then
    cat "$WORK/install.log"
    echo "FAIL: phpBB did not install"
    exit 1
fi

step "Fake Auth0 on https://auth.test:$AUTH_PORT"
python3 "$HERE/fake_auth0.py" --port "$AUTH_PORT" --cert "$WORK/auth.crt" --key "$WORK/auth.key" \
    --issuer "https://auth.test:$AUTH_PORT/" --client-id "$CLIENT_ID" --client-secret "$CLIENT_SECRET" \
    --callback "$CALLBACK" >"$WORK/fake_auth0.log" 2>&1 &
AUTH_PID=$!

step "Forum container"
docker run -d --name "$FORUM" --network "$NET" -p "127.0.0.1:$FORUM_PORT:80" \
    --add-host "auth.test:host-gateway" --tmpfs /mnt/phpbb \
    -v "$WORK/ca.crt:/certs/e2e-ca.crt:ro" -v "$HERE/php:/e2e:ro" \
    -e PHPBB_DB_HOST="$MYSQL" -e PHPBB_DB_NAME=phpbb -e PHPBB_DB_USER=phpbb \
    -e PHPBB_DB_PASS="$DB_PASS" -e PHPBB_TABLE_PREFIX=phpbb_ \
    -e AUTH0_DOMAIN="auth.test:$AUTH_PORT" -e AUTH0_CLIENT_ID="$CLIENT_ID" \
    -e AUTH0_CLIENT_SECRET="$CLIENT_SECRET" -e AUTH0_GROUPS_CLAIM=https://trigpointing.uk/roles \
    --entrypoint sh "$IMAGE" \
    -c 'cp /certs/e2e-ca.crt /usr/local/share/ca-certificates/ && update-ca-certificates >/dev/null 2>&1 && exec /usr/local/bin/docker-entrypoint.sh' \
    >/dev/null

forum_ready() {
    [ "$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: forum.test' -H 'X-Forwarded-Proto: https' \
        "http://127.0.0.1:$FORUM_PORT/viewforum.php?f=2")" = 200 ]
}
wait_for 90 "the forum" forum_ready

step "Seed accounts and live settings"
docker exec -u www-data "$FORUM" php /e2e/seed.php >"$WORK/ids.json"
cat "$WORK/ids.json"

step "Scenarios"
python3 "$HERE/test_flows.py" --forum "http://127.0.0.1:$FORUM_PORT" --auth "https://127.0.0.1:$AUTH_PORT" \
    --auth-host "auth.test:$AUTH_PORT" --ca "$WORK/ca.crt" --ids "$WORK/ids.json" \
    --mysql "$MYSQL" --forum-container "$FORUM"

step "Container log hygiene"
docker logs "$FORUM" >"$WORK/forum.log" 2>&1
if grep -qF "$DB_PASS" "$WORK/forum.log"; then
    echo "FAIL: the database password appears in the container log"
    exit 1
fi
if grep -qE '[A-Za-z0-9._-]+@example\.org' "$WORK/forum.log"; then
    echo "FAIL: member email addresses appear in the container log"
    exit 1
fi
echo "ok: no database password or member emails in the container log"
