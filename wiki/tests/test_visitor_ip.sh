#!/usr/bin/env bash
# Checks which visitor address the wiki image gives PHP, and so MediaWiki.
#
# Usage: wiki/tests/test_visitor_ip.sh IMAGE
set -euo pipefail

IMAGE=${1:?usage: test_visitor_ip.sh IMAGE}
WORK=$(mktemp -d)
CONTAINER=
cleanup() {
    [ -z "$CONTAINER" ] || docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
    rm -rf "$WORK"
}
trap cleanup EXIT

echo '<?php echo $_SERVER["REMOTE_ADDR"];' >"$WORK/probe.php"
chmod 755 "$WORK"
chmod 644 "$WORK/probe.php"

# Docker connects from its bridge, a private address, as the load balancer does
CONTAINER=$(docker run -d -p 127.0.0.1::80 -v "$WORK/probe.php:/var/www/html/probe.php:ro" "$IMAGE")
URL="http://$(docker port "$CONTAINER" 80/tcp | head -1)/probe.php"
for _ in $(seq 1 30); do
    curl -fs -o /dev/null "$URL" && break
    sleep 1
done

direct=$(curl -fsS "$URL")
failures=0
# expect WANTED DESCRIPTION [CURL ARGS...]
expect() {
    local want=$1 what=$2 got
    shift 2
    got=$(curl -fsS "$@" "$URL")
    if [ "$got" = "$want" ]; then
        echo "PASS $what"
    else
        echo "FAIL $what: PHP saw $got, expected $want"
        failures=$((failures + 1))
    fi
}

expect 203.0.113.10 "visitor's IPv4 address" -H 'CF-Connecting-IP: 203.0.113.10'
expect 2001:db8::7 "visitor's IPv6 address" -H 'CF-Connecting-IP: 2001:db8::7'
expect "$direct" "no header, as in health checks"
expect "$direct" "private address in the header ignored" -H 'CF-Connecting-IP: 10.1.2.3'
expect "$direct" "X-Forwarded-For ignored" -H 'X-Forwarded-For: 203.0.113.66'

exit $((failures > 0))
