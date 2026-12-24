#!/usr/bin/env python3
"""
One-off (December 2026): delete dormant accounts.

An account is deleted only if all of these hold:

- no Auth0 identity (auth0_user_id empty), so it has never signed in through
  Auth0, and it cannot reach the forum or wiki, which only sign in through
  Auth0;
- no logs, drafts included, and no photos;
- nothing else refers to it: no trig lists or list items, photo ratings, trigs
  created or administered, archive emails, medals, notifications or photo
  hidden-object reports;
- no change since 2025, counting upd_timestamp. The one exception is the
  2026-01-19 14:36 batch, when the status_max -> default_groups migration
  (alembic, commit 3aeea263) stamped every user with a non-default
  status_max; that was not member activity;
- not an account a member deleted and that was anonymised in place
  (Deleted-NNNNNN with no email). These have a 2026 upd_timestamp anyway.

Before the deletion, on 2026-12-21, the forum (phpBB users, posts, sessions)
and wiki (MediaWiki users, edits, log entries) were checked for any activity
in 2026 by members with the same email address or username. None of the
dormant accounts matched. Every forum or wiki member active in 2026 has an
Auth0-linked website account.

Dry run by default: lists the accounts and writes them, every column, as JSON
lines to --backup-file, so a deleted row can be put back by hand. With --apply
it deletes exactly the accounts in --backup-file, checking every condition
again in the DELETE, and prints the rowcount:

    DELETE FROM "user" WHERE id = ANY(<ids>) AND <the conditions above>

Usage (needs `make postgres-tunnel` running). Keep the backup file out of the
repository: it holds email addresses.

    source scripts/set-db-env-production.sh
    python scripts/delete_dormant_accounts.py --backup-file ~/tuk-audit/dormant.jsonl
    python scripts/delete_dormant_accounts.py --apply --backup-file ~/tuk-audit/dormant.jsonl
"""

import argparse
import json
import os
import sys
from datetime import date, datetime, time

import psycopg2
import psycopg2.extras

# Every condition an account must meet, checked when listing and again when
# deleting. Uses the alias u for "user".
CONDITIONS = """
    coalesce(u.auth0_user_id, '') = ''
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
    AND (
        u.upd_timestamp IS NULL
        OR u.upd_timestamp < '2026-01-01'
        OR (u.upd_timestamp >= '2026-01-19 14:36:00'
            AND u.upd_timestamp < '2026-01-19 14:37:00')
    )
    AND NOT (u.name ~ '^Deleted-[0-9]{6}$' AND coalesce(u.email, '') = '')
"""

SELECT_SQL = f'SELECT u.* FROM "user" u WHERE {CONDITIONS} ORDER BY u.id'

DELETE_SQL = f"""
DELETE FROM "user" u
WHERE u.id = ANY(%(ids)s)
  AND {CONDITIONS}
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


def to_json(value):
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    raise TypeError(f"cannot serialise {type(value).__name__}")


def dry_run(conn, backup_file: str) -> None:
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute(SELECT_SQL)
        rows = cur.fetchall()
    conn.rollback()

    if os.path.exists(backup_file):
        sys.exit(f"Error: {backup_file} exists; choose a new file for a fresh list.")
    os.makedirs(os.path.dirname(os.path.abspath(backup_file)), exist_ok=True)
    with open(backup_file, "w", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(dict(row), default=to_json, ensure_ascii=False))
            out.write("\n")

    by_year: dict[str, int] = {}
    for row in rows:
        year = str(row["crt_date"].year) if row["crt_date"] else "?"
        by_year[year] = by_year.get(year, 0) + 1
    print(f"[{os.environ.get('ENVIRONMENT', '?')}] DRY RUN: {len(rows)} accounts")
    print(
        "  created by year: "
        + ", ".join(f"{y}: {n}" for y, n in sorted(by_year.items()))
    )
    print(f"  backup written to {backup_file}")
    print("  re-run with --apply and the same --backup-file to delete them")


def apply(conn, backup_file: str) -> None:
    with open(backup_file, encoding="utf-8") as backup:
        ids = [json.loads(line)["id"] for line in backup if line.strip()]
    if not ids:
        sys.exit(f"Error: no accounts in {backup_file}.")

    environment = os.environ.get("ENVIRONMENT", "?")
    with conn.cursor() as cur:
        cur.execute(DELETE_SQL, {"ids": ids})
        deleted = cur.rowcount
        if deleted > len(ids):
            conn.rollback()
            sys.exit(
                f"Error: DELETE matched {deleted} rows for {len(ids)} ids; rolled back."
            )
    conn.commit()

    print(
        f'[{environment}] DELETE FROM "user": rowcount={deleted} of {len(ids)} listed'
    )
    if deleted < len(ids):
        print(
            f"  {len(ids) - deleted} listed accounts no longer met the conditions "
            "(changed since the dry run) and were kept"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--backup-file",
        required=True,
        help="JSON-lines file: written by the dry run, read by --apply",
    )
    parser.add_argument(
        "--apply", action="store_true", help="delete the accounts in --backup-file"
    )
    args = parser.parse_args()

    conn = connect()
    try:
        if args.apply:
            apply(conn, args.backup_file)
        else:
            dry_run(conn, args.backup_file)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
