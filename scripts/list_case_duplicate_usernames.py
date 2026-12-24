#!/usr/bin/env python3
"""
List usernames that differ only by letter case or spacing.

Since December 2026 the API refuses a new name that matches an existing one
in this way (crud.user.get_user_by_name_any_case), but the database's unique
constraint on user.name is still exact, so pairs made before then, such as
"Alex" and "alex" or "Peter Rose" and " Peter Rose", remain. The forum
compares names case-insensitively, so only the first of such a group to sign
in there gets the plain name.

Names are grouped by lower case, with outer whitespace trimmed and inner runs
of whitespace collapsed, the same key the API uses. `differs_by` says whether
a group's names differ by case, spacing or both. A new group would mean the
API check was bypassed (two sign-ups at the same moment can race past it).

Read-only. Writes CSV to stdout (or --output), one row per account, grouped,
and a summary to stderr. Columns:

    group, differs_by, id, name, auth0_linked, crt_date,
    logs, published_logs, last_logged, photos
    last_login, logins_count   (with --auth0; blank for unlinked accounts)

The database does not record sign-ins. With --auth0 the script asks Auth0's
Management API for each linked account's last_login and logins_count, using
the M2M credentials in fastapi-$ENVIRONMENT-app-secrets. Auth0 has no
sign-in record for accounts that never linked, or for sign-ins before the move
to Auth0.

Usage (needs `make postgres-tunnel` running):

    source scripts/set-db-env-production.sh
    python scripts/list_case_duplicate_usernames.py > pairs.csv
    python scripts/list_case_duplicate_usernames.py --auth0 --output pairs.csv
"""

import argparse
import csv
import json
import os
import sys
import time
from urllib.parse import quote

import psycopg2

DUPLICATES_SQL = r"""
WITH u AS (
    SELECT id, name, auth0_user_id, crt_date,
           lower(regexp_replace(regexp_replace(name, '^\s+|\s+$', '', 'g'),
                                '\s+', ' ', 'g')) AS key
    FROM "user"
),
groups AS (
    SELECT key FROM u GROUP BY key HAVING count(*) > 1
)
SELECT u.key,
       u.id,
       u.name,
       u.auth0_user_id,
       u.crt_date,
       count(l.id) AS logs,
       count(l.id) FILTER (WHERE l.status = 'P') AS published_logs,
       max(l.date) AS last_logged,
       (SELECT count(*) FROM tphoto p JOIN tlog pl ON pl.id = p.tlog_id
         WHERE pl.user_id = u.id) AS photos
FROM u
JOIN groups g ON g.key = u.key
LEFT JOIN tlog l ON l.user_id = u.id
GROUP BY u.key, u.id, u.name, u.auth0_user_id, u.crt_date
ORDER BY u.key, u.id
"""

COLUMNS = [
    "group",
    "differs_by",
    "id",
    "name",
    "auth0_linked",
    "crt_date",
    "logs",
    "published_logs",
    "last_logged",
    "photos",
]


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


def differs_by(names: list[str]) -> str:
    """'case', 'spacing' or 'case and spacing' for one group of names."""
    spacing = len({" ".join(n.split()) for n in names}) < len(set(names))
    case = len({" ".join(n.split()) for n in names}) > 1
    if case and spacing:
        return "case and spacing"
    return "spacing" if spacing else "case"


class Auth0Logins:
    """last_login and logins_count for Auth0 users, one Management API call each."""

    def __init__(self, environment: str):
        import boto3
        import requests

        self._requests = requests
        secrets = json.loads(
            boto3.client("secretsmanager", region_name="eu-west-1").get_secret_value(
                SecretId=f"fastapi-{environment}-app-secrets"
            )["SecretString"]
        )
        self._domain = secrets["auth0_tenant_domain"]
        token = requests.post(
            f"https://{self._domain}/oauth/token",
            json={
                "grant_type": "client_credentials",
                "client_id": secrets["auth0_m2m_client_id"],
                "client_secret": secrets["auth0_m2m_client_secret"],
                "audience": f"https://{self._domain}/api/v2/",
            },
            timeout=30,
        )
        token.raise_for_status()
        self._headers = {"Authorization": f"Bearer {token.json()['access_token']}"}

    def lookup(self, auth0_user_id: str) -> tuple[str, str]:
        url = f"https://{self._domain}/api/v2/users/{quote(auth0_user_id, safe='')}"
        for _ in range(5):
            response = self._requests.get(
                url,
                headers=self._headers,
                params={"fields": "last_login,logins_count", "include_fields": "true"},
                timeout=30,
            )
            if response.status_code == 429:
                time.sleep(int(response.headers.get("retry-after", "2")))
                continue
            if response.status_code == 404:
                return "not in Auth0", ""
            response.raise_for_status()
            user = response.json()
            return user.get("last_login", ""), str(user.get("logins_count", ""))
        return "rate limited", ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", help="CSV file to write (default: stdout)")
    parser.add_argument(
        "--auth0",
        action="store_true",
        help="add last_login and logins_count from Auth0 for linked accounts",
    )
    args = parser.parse_args()

    environment = os.environ.get("ENVIRONMENT", "")
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute(DUPLICATES_SQL)
        rows = cur.fetchall()

    names_by_key: dict[str, list[str]] = {}
    for key, _id, name, *_ in rows:
        names_by_key.setdefault(key, []).append(name)
    group_numbers = {key: n for n, key in enumerate(names_by_key, start=1)}

    auth0 = None
    if args.auth0:
        if environment not in ("staging", "production"):
            sys.exit("Error: ENVIRONMENT must be staging or production for --auth0.")
        auth0 = Auth0Logins(environment)

    out = (
        open(args.output, "w", newline="", encoding="utf-8")
        if args.output
        else sys.stdout
    )
    try:
        writer = csv.writer(out)
        writer.writerow(COLUMNS + (["last_login", "logins_count"] if auth0 else []))
        for (
            key,
            user_id,
            name,
            auth0_user_id,
            crt_date,
            logs,
            published,
            last,
            photos,
        ) in rows:
            row = [
                group_numbers[key],
                differs_by(names_by_key[key]),
                user_id,
                name,
                "Y" if auth0_user_id else "N",
                crt_date,
                logs,
                published,
                last,
                photos,
            ]
            if auth0:
                row += list(auth0.lookup(auth0_user_id)) if auth0_user_id else ["", ""]
            writer.writerow(row)
    finally:
        if args.output:
            out.close()

    kinds: dict[str, int] = {}
    for names in names_by_key.values():
        kinds[differs_by(names)] = kinds.get(differs_by(names), 0) + 1
    print(
        f"[{environment or '?'}] {len(names_by_key)} groups covering {len(rows)} "
        f"accounts: "
        + ", ".join(f"{n} differ by {k}" for k, n in sorted(kinds.items())),
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
