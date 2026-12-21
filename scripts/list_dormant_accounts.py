#!/usr/bin/env python3
"""
List accounts that have never been linked to Auth0 and have never logged.

These accounts have no Auth0 identity, so they have never signed in through
Auth0, and have no logs, drafts included, so no photos either. Almost all are
legacy sign-ups that never verified their email address. They include spam
and attack-probe sign-ups (about a hundred SQL-injection probe accounts, plus
a few holding HTML or script in their name), and members who deleted their own
account and were anonymised in place.

Read-only. Writes CSV to stdout (or --output) and a summary to stderr. The
other columns show whatever else refers to the account, to help decide
whether it can simply be deleted:

    trig_lists        lists the account owns (deleted with the account)
    list_items        list items it created or last updated (would be set NULL)
    photo_votes       photo ratings it gave (would be set NULL)
    trigs_referenced  trigs naming it as creator or admin (would be set NULL)
    archives          archive emails sent to it (deleted with the account)
    anonymised        the member deleted their own account (Deleted-NNNNNN)
    name_ok           whether the name passes today's rules for new names

Usage (needs `make postgres-tunnel` running):

    source scripts/set-db-env-production.sh
    python scripts/list_dormant_accounts.py > dormant.csv
    python scripts/list_dormant_accounts.py --output dormant.csv
"""

import argparse
import csv
import os
import sys
from pathlib import Path

import psycopg2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from api.utils.username import normalise_username  # noqa: E402

DORMANT_SQL = """
SELECT u.id,
       u.name,
       u.crt_date,
       u.upd_timestamp,
       coalesce(u.email_valid, 'N') AS email_valid,
       u.has_avatar,
       (SELECT count(*) FROM trig_list t WHERE t.owner_id = u.id) AS trig_lists,
       (SELECT count(*) FROM trig_list_item i
         WHERE i.created_by = u.id OR i.updated_by = u.id) AS list_items,
       (SELECT count(*) FROM tphotovote v WHERE v.user_id = u.id) AS photo_votes,
       (SELECT count(*) FROM trig t
         WHERE t.crt_user_id = u.id OR t.admin_user_id = u.id) AS trigs_referenced,
       (SELECT count(*) FROM user_archive a WHERE a.user_id = u.id) AS archives,
       CASE WHEN u.name ~ '^Deleted-[0-9]{6}$' AND coalesce(u.email, '') = ''
            THEN 'Y' ELSE 'N' END AS anonymised
FROM "user" u
WHERE coalesce(u.auth0_user_id, '') = ''
  AND NOT EXISTS (SELECT 1 FROM tlog l WHERE l.user_id = u.id)
ORDER BY u.id
"""

COLUMNS = [
    "id",
    "name",
    "crt_date",
    "upd_timestamp",
    "email_valid",
    "has_avatar",
    "trig_lists",
    "list_items",
    "photo_votes",
    "trigs_referenced",
    "archives",
    "anonymised",
    "name_ok",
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


def name_ok(name: str) -> bool:
    try:
        return normalise_username(name) == name
    except ValueError:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", help="CSV file to write (default: stdout)")
    args = parser.parse_args()

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute(DORMANT_SQL)
        rows = cur.fetchall()

    out = (
        open(args.output, "w", newline="", encoding="utf-8")
        if args.output
        else sys.stdout
    )
    try:
        writer = csv.writer(out)
        writer.writerow(COLUMNS)
        for row in rows:
            writer.writerow([*row, "Y" if name_ok(row[1]) else "N"])
    finally:
        if args.output:
            out.close()

    referenced = sum(1 for r in rows if any(r[6:11]))
    anonymised = sum(1 for r in rows if r[11] == "Y")
    print(
        f"[{os.environ.get('ENVIRONMENT', '?')}] {len(rows)} accounts are unlinked "
        f"and have never logged ({anonymised} anonymised after self-deletion); "
        f"{referenced} are referenced elsewhere "
        f"(lists, list items, photo votes, trigs or archives); "
        f"{sum(1 for r in rows if not name_ok(r[1]))} have names that break "
        "today's rules.",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
