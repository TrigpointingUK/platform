#!/usr/bin/env python3
"""
One-off (December 2026): delete given accounts that have an Auth0 identity
but were never used.

Written for the older half of case-duplicate username pairs (see
list_case_duplicate_usernames.py), such as "Bill" next to an active "bill":
accounts the November 2025 bulk migration gave an Auth0 user, which has
never signed in.

Does what the account-deletion purge (services/account_deletion_service.py,
purge_all) does for a member with no content: removes the user row and the
Auth0 user, then clears cached responses that can list the name. There are no
logs, photos or avatar to remove, and the script refuses any account that
has them. It skips the purge's ops email; this script's output is the record.

An account is deleted only if all of these hold, checked when listing and
again at deletion:

- it has an auth0_user_id, and Auth0 reports no sign-in (logins_count 0 or
  absent), the same email address as the database, and either no
  app_metadata.database_user_id or this account's id. An id named in
  --allow-signed-in may have signed in, but only the sign-ins Auth0 reported
  at the dry run: one more since then keeps the account;
- no logs, photos, photo ratings, trig lists or list items, trigs created or
  administered, archive emails, medals, notifications, photo hidden-object
  reports or avatar.

Dry run by default: checks each id and writes the rows, every column, plus the
Auth0 user, as JSON lines to --backup-file. With --apply, for each account in
--backup-file: DELETE the row inside a transaction (re-checking the
conditions), DELETE the Auth0 user, and commit only if both succeed. With
--redis-url, it then clears the cached user lists, site stats and search
results (keys under fastapi:$ENVIRONMENT:), as the purge does.

Usage (needs `make postgres-tunnel`; `make redis-tunnel` for --redis-url):

    source scripts/set-db-env-production.sh
    python scripts/delete_unused_auth0_accounts.py --ids 15742 16144 \\
        --backup-file ~/tuk-audit/unused-auth0.jsonl
    python scripts/delete_unused_auth0_accounts.py --apply \\
        --backup-file ~/tuk-audit/unused-auth0.jsonl \\
        [--redis-url redis://127.0.0.1:6379]
"""

import argparse
import json
import os
import sys
from datetime import date, datetime, time
from urllib.parse import quote

import boto3
import psycopg2
import psycopg2.extras
import requests

NO_REFERENCES = """
    coalesce(u.auth0_user_id, '') <> ''
    AND NOT u.has_avatar
    AND NOT EXISTS (SELECT 1 FROM tlog l WHERE l.user_id = u.id)
    AND NOT EXISTS (SELECT 1 FROM tphoto p WHERE p.user_id = u.id)
    AND NOT EXISTS (SELECT 1 FROM tphotovote v WHERE v.user_id = u.id)
    AND NOT EXISTS (SELECT 1 FROM trig_list t WHERE t.owner_id = u.id)
    AND NOT EXISTS (SELECT 1 FROM trig_list_item i
                    WHERE i.created_by = u.id OR i.updated_by = u.id)
    AND NOT EXISTS (SELECT 1 FROM trig t
                    WHERE t.crt_user_id = u.id OR t.admin_user_id = u.id)
    AND NOT EXISTS (SELECT 1 FROM user_archive a WHERE a.user_id = u.id)
    AND NOT EXISTS (SELECT 1 FROM medal_award m WHERE m.user_id = u.id)
    AND NOT EXISTS (SELECT 1 FROM notification n WHERE n.user_id = u.id)
    AND NOT EXISTS (SELECT 1 FROM photo_hidden_object h WHERE h.user_id = u.id)
"""

SELECT_SQL = f"""
SELECT u.* FROM "user" u
WHERE u.id = ANY(%(ids)s) AND {NO_REFERENCES}
ORDER BY u.id
"""

DELETE_SQL = f"""
DELETE FROM "user" u
WHERE u.id = %(id)s AND u.auth0_user_id = %(auth0_user_id)s AND {NO_REFERENCES}
"""

# The cache families account_deletion_service clears that can list a name
CACHE_PATTERNS = ["stats:site:*", "users:list:*", "search_users*", "unified_search*"]


def connect():
    missing = [k for k in ("DB_HOST", "DB_USER", "DB_NAME") if not os.environ.get(k)]
    if missing:
        sys.exit(
            f"Error: {', '.join(missing)} not set. "
            "source scripts/set-db-env-production.sh (or -staging) first."
        )
    return psycopg2.connect(
        host=os.environ["DB_HOST"],
        port=os.environ.get("DB_PORT", "5432"),
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ.get("DB_PASSWORD", ""),
        sslmode="require",
    )


def environment() -> str:
    env = os.environ.get("ENVIRONMENT", "")
    if env not in ("staging", "production"):
        sys.exit("Error: ENVIRONMENT must be staging or production.")
    return env


class Auth0:
    def __init__(self, env: str):
        secrets = json.loads(
            boto3.client("secretsmanager", region_name="eu-west-1").get_secret_value(
                SecretId=f"fastapi-{env}-app-secrets"
            )["SecretString"]
        )
        self.domain = secrets["auth0_tenant_domain"]
        token = requests.post(
            f"https://{self.domain}/oauth/token",
            json={
                "grant_type": "client_credentials",
                "client_id": secrets["auth0_m2m_client_id"],
                "client_secret": secrets["auth0_m2m_client_secret"],
                "audience": f"https://{self.domain}/api/v2/",
            },
            timeout=30,
        )
        token.raise_for_status()
        self.headers = {"Authorization": f"Bearer {token.json()['access_token']}"}

    def _url(self, auth0_user_id: str) -> str:
        return f"https://{self.domain}/api/v2/users/{quote(auth0_user_id, safe='')}"

    def get(self, auth0_user_id: str) -> dict | None:
        response = requests.get(
            self._url(auth0_user_id), headers=self.headers, timeout=30
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def delete(self, auth0_user_id: str) -> None:
        response = requests.delete(
            self._url(auth0_user_id), headers=self.headers, timeout=30
        )
        response.raise_for_status()


def auth0_problem(
    row: dict, auth0_user: dict | None, allowed_logins: int | None = None
) -> str | None:
    """
    Why the Auth0 user rules the account out, or None if it doesn't.

    allowed_logins is set for an account named in --allow-signed-in: the
    logins_count Auth0 reported at the dry run. Any sign-in since then still
    rules it out.
    """
    if auth0_user is None:
        return "Auth0 user not found"
    logins = auth0_user.get("logins_count") or 0
    if allowed_logins is None:
        if logins or auth0_user.get("last_login"):
            return f"has signed in ({logins} logins); see --allow-signed-in"
    elif logins > allowed_logins:
        return f"signed in again since the dry run ({logins} logins)"
    if (auth0_user.get("email") or "").lower() != (row["email"] or "").lower():
        return "Auth0 email differs from the database"
    linked_id = (auth0_user.get("app_metadata") or {}).get("database_user_id")
    if linked_id not in (None, row["id"]):
        return f"Auth0 user belongs to database user {linked_id}"
    return None


def to_json(value):
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    raise TypeError(f"cannot serialise {type(value).__name__}")


def dry_run(
    conn, auth0: Auth0, ids: list[int], allow_signed_in: set[int], backup_file: str
) -> None:
    if os.path.exists(backup_file):
        sys.exit(f"Error: {backup_file} exists; choose a new file.")
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute(SELECT_SQL, {"ids": ids})
        rows = {row["id"]: dict(row) for row in cur.fetchall()}
    conn.rollback()

    chosen = []
    for user_id in ids:
        row = rows.get(user_id)
        if row is None:
            print(f"  skip {user_id}: missing, unlinked, or has content or references")
            continue
        auth0_user = auth0.get(row["auth0_user_id"])
        allowed_logins = (
            (auth0_user or {}).get("logins_count") or 0
            if user_id in allow_signed_in
            else None
        )
        problem = auth0_problem(row, auth0_user, allowed_logins)
        if problem:
            print(f"  skip {user_id} {row['name']!r}: {problem}")
            continue
        chosen.append(
            {"user": row, "auth0": auth0_user, "allowed_logins": allowed_logins}
        )
        signed_in = f", {allowed_logins} sign-ins allowed" if allowed_logins else ""
        print(
            f"  will delete {user_id} {row['name']!r} "
            f"({row['auth0_user_id']}{signed_in})"
        )

    os.makedirs(os.path.dirname(os.path.abspath(backup_file)), exist_ok=True)
    with open(backup_file, "w", encoding="utf-8") as out:
        for entry in chosen:
            out.write(json.dumps(entry, default=to_json, ensure_ascii=False) + "\n")
    os.chmod(backup_file, 0o600)
    print(
        f"[{os.environ['ENVIRONMENT']}] DRY RUN: {len(chosen)} of {len(ids)} "
        f"to delete; backup written to {backup_file}"
    )


def apply(conn, auth0: Auth0, backup_file: str, redis_url: str | None) -> None:
    with open(backup_file, encoding="utf-8") as backup:
        entries = [json.loads(line) for line in backup if line.strip()]
    env = os.environ["ENVIRONMENT"]
    deleted = 0
    for entry in entries:
        user = entry["user"]
        label = f"{user['id']} {user['name']!r}"
        problem = auth0_problem(
            user, auth0.get(user["auth0_user_id"]), entry.get("allowed_logins")
        )
        if problem:
            print(f"  kept {label}: {problem}")
            continue
        with conn.cursor() as cur:
            cur.execute(
                DELETE_SQL, {"id": user["id"], "auth0_user_id": user["auth0_user_id"]}
            )
            if cur.rowcount != 1:
                conn.rollback()
                print(f"  kept {label}: no longer meets the conditions (rowcount 0)")
                continue
            try:
                auth0.delete(user["auth0_user_id"])
            except requests.RequestException as error:
                conn.rollback()
                print(f"  kept {label}: Auth0 delete failed ({error}); row restored")
                continue
        conn.commit()
        deleted += 1
        print(f"  deleted {label}: user row (rowcount 1) and Auth0 user")
    print(f"[{env}] deleted {deleted} of {len(entries)} accounts")

    if not deleted:
        return
    if not redis_url:
        print("  caches not cleared (no --redis-url); cached lists expire within 12h")
        return
    import redis

    client = redis.from_url(redis_url, socket_timeout=10)
    removed = 0
    for pattern in CACHE_PATTERNS:
        keys = list(client.scan_iter(match=f"fastapi:{env}:{pattern}", count=500))
        if keys:
            removed += client.delete(*keys)
    print(f"  cleared {removed} cached responses ({', '.join(CACHE_PATTERNS)})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ids", type=int, nargs="+", help="user ids (dry run)")
    parser.add_argument("--backup-file", required=True)
    parser.add_argument(
        "--allow-signed-in",
        type=int,
        nargs="+",
        default=[],
        metavar="ID",
        help="ids from --ids that may be deleted although they have signed in "
        "(only the sign-ins seen at the dry run; content rules still apply)",
    )
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--redis-url", help="clear caches after --apply")
    args = parser.parse_args()
    if not args.apply and not args.ids:
        parser.error("--ids is required for a dry run")

    env = environment()
    auth0 = Auth0(env)
    conn = connect()
    try:
        if args.apply:
            apply(conn, auth0, args.backup_file, args.redis_url)
        else:
            dry_run(conn, auth0, args.ids, set(args.allow_signed_in), args.backup_file)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
