#!/usr/bin/env python3
"""
One-off: move members from archive_frequency 'N' (never) to 'Y' (yearly).

New members default to yearly archives (migration 93c3df6e8e26). This brings
existing members into line, limited to those who have used the site recently:

- archive_frequency = 'N', non-empty email (email_valid is NOT required:
  send_archives only mails email_valid = 'Y', so members flipped with an
  invalid address start receiving archives once they verify it);
- at least one published log;
- has signed in through Auth0 at least once (logins_count > 0), checked
  against a fresh Auth0 user export;
- has never had a *scheduled* archive (any user_archive row sent at a
  frequency other than 'N'). Being on 'N' after a scheduled archive means the
  member switched archives off. One-off archives requested while on 'N' do not
  count as opting out.

Dry run by default: prints counts only. With --apply it updates exactly the
selected IDs (still guarded by archive_frequency = 'N'), prints the rowcount
and writes the IDs to --audit-file so the change can be reviewed or reversed:

    UPDATE "user" SET archive_frequency = 'N' WHERE id = ANY(<ids>);

Usage (needs `make postgres-tunnel` running):

    source scripts/set-db-env-production.sh
    python scripts/flip_archive_frequency_yearly.py            # dry run
    python scripts/flip_archive_frequency_yearly.py --apply --audit-file flipped.ids

The next send_archives run (03:00 UTC) mails everyone flipped whose account is
at least a year old; newer accounts get their first archive on the anniversary.
"""

import argparse
import gzip
import io
import json
import os
import sys
import time
from datetime import datetime, timezone

import boto3
import psycopg2
import requests

CANDIDATES_SQL = """
SELECT u.id, u.auth0_user_id, coalesce(u.email_valid, 'N')
FROM "user" u
WHERE u.archive_frequency = 'N'
  AND coalesce(u.email, '') <> ''
  AND u.auth0_user_id IS NOT NULL
  AND EXISTS (SELECT 1 FROM tlog l WHERE l.user_id = u.id AND l.status = 'P')
  AND NOT EXISTS (
      SELECT 1 FROM user_archive a
      WHERE a.user_id = u.id AND a.frequency_at_send <> 'N'
  )
"""

UPDATE_SQL = """
UPDATE "user" SET archive_frequency = 'Y'
WHERE id = ANY(%(ids)s) AND archive_frequency = 'N'
"""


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


def auth0_signed_in_ids(environment: str) -> set[str]:
    """Auth0 user_ids with at least one recorded login, from a users export."""
    secrets = json.loads(
        boto3.client("secretsmanager", region_name="eu-west-1").get_secret_value(
            SecretId=f"fastapi-{environment}-app-secrets"
        )["SecretString"]
    )
    domain = secrets["auth0_tenant_domain"]
    token = requests.post(
        f"https://{domain}/oauth/token",
        json={
            "grant_type": "client_credentials",
            "client_id": secrets["auth0_m2m_client_id"],
            "client_secret": secrets["auth0_m2m_client_secret"],
            "audience": f"https://{domain}/api/v2/",
        },
        timeout=30,
    )
    token.raise_for_status()
    headers = {"Authorization": f"Bearer {token.json()['access_token']}"}

    job = requests.post(
        f"https://{domain}/api/v2/jobs/users-exports",
        headers=headers,
        json={
            "format": "json",
            "fields": [{"name": "user_id"}, {"name": "logins_count"}],
        },
        timeout=30,
    )
    job.raise_for_status()
    job_id = job.json()["id"]
    print(f"Auth0 export job {job_id} started...")
    for _ in range(120):
        status = requests.get(
            f"https://{domain}/api/v2/jobs/{job_id}", headers=headers, timeout=30
        ).json()
        if status.get("status") == "completed":
            break
        if status.get("status") == "failed":
            sys.exit(f"Auth0 export failed: {status}")
        time.sleep(5)
    else:
        sys.exit("Auth0 export did not finish within 10 minutes")

    data = requests.get(status["location"], timeout=120)
    data.raise_for_status()
    signed_in: set[str] = set()
    total = 0
    with gzip.open(io.BytesIO(data.content), "rt") as f:
        for line in f:
            if not line.strip():
                continue
            total += 1
            row = json.loads(line)
            if (row.get("logins_count") or 0) > 0 and row.get("user_id"):
                signed_in.add(row["user_id"])
    print(f"Auth0 users: {total}, signed in at least once: {len(signed_in)}")
    return signed_in


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="perform the update")
    parser.add_argument(
        "--audit-file",
        help="where --apply writes the flipped user IDs (required with --apply)",
    )
    args = parser.parse_args()
    if args.apply and not args.audit_file:
        parser.error("--apply needs --audit-file")

    environment = os.environ.get("ENVIRONMENT", "")
    if environment not in ("staging", "production"):
        sys.exit("ENVIRONMENT must be staging or production (set by the env script)")
    print(f"Environment: {environment} (database {os.environ.get('DB_NAME')})")

    signed_in = auth0_signed_in_ids(environment)

    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(CANDIDATES_SQL)
            rows = cur.fetchall()
        selected = [(uid, ev) for uid, auth0_id, ev in rows if auth0_id in signed_in]
        ids = sorted(uid for uid, _ in selected)
        mailable = sum(1 for _, ev in selected if ev == "Y")
        print(
            f"Database candidates (never, has email, logs, no scheduled archive): {len(rows)}"
        )
        print(f"... of which signed in through Auth0: {len(ids)}")
        print(f"    email_valid = 'Y' (mailed at the next run): {mailable}")
        print(f"    email_valid <> 'Y' (mailed once verified):  {len(ids) - mailable}")

        if not args.apply:
            print("Dry run: nothing changed. Re-run with --apply --audit-file PATH.")
            return

        with conn.cursor() as cur:
            cur.execute(UPDATE_SQL, {"ids": ids})
            print(
                f"UPDATE user SET archive_frequency='Y': {cur.rowcount} row(s) updated"
            )
        conn.commit()

        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with open(args.audit_file, "w") as f:
            f.write(f"# archive_frequency N -> Y, {environment}, {stamp}\n")
            f.writelines(f"{uid}\n" for uid in ids)
        print(f"Wrote {len(ids)} ID(s) to {args.audit_file}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
