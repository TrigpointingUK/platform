#!/usr/bin/env python3
"""Delete every cached OpenGraph card so each is redrawn under the current rules.

Cards drawn before the Dec 2026 fixes can show draft logs, photos on draft logs,
or photos deleted since (security audit run-3 #4, #8, #10, #39). Staging also
wrote its cards over production's keys until the API started prefixing them with
the environment. The API redraws a card the next time it is asked for one, so
deleting them all is safe. Paid OS tiles come from the shared tile cache and are
now counted against the tile limits.

No database access is needed. It uses your local AWS credentials.

Usage:
    python scripts/purge_opengraph_cards.py            # count only
    python scripts/purge_opengraph_cards.py --apply    # delete
"""

import argparse
import sys

import boto3

BUCKET = "trigpointinguk-opengraph"
BATCH = 1000  # most keys one DeleteObjects call accepts


def list_card_keys(s3) -> list[str]:
    keys: list[str] = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET):
        keys.extend(
            obj["Key"]
            for obj in page.get("Contents", [])
            if obj["Key"].endswith(".png")
        )
    return keys


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="delete the cards")
    args = parser.parse_args()

    s3 = boto3.client("s3")
    keys = list_card_keys(s3)
    by_prefix: dict[str, int] = {}
    for key in keys:
        prefix = key.rsplit("/", 1)[0]
        by_prefix[prefix] = by_prefix.get(prefix, 0) + 1
    for prefix, n in sorted(by_prefix.items()):
        print(f"{prefix}/: {n} cards")
    print(f"Total: {len(keys)} cards in {BUCKET}")

    if not args.apply:
        print("Nothing deleted. Run again with --apply to delete them.")
        return 0

    deleted = failed = 0
    for start in range(0, len(keys), BATCH):
        chunk = keys[start : start + BATCH]
        resp = s3.delete_objects(
            Bucket=BUCKET,
            Delete={"Objects": [{"Key": k} for k in chunk], "Quiet": True},
        )
        errors = resp.get("Errors", [])
        for err in errors:
            print(f"Failed: {err.get('Key')}: {err.get('Message')}", file=sys.stderr)
        failed += len(errors)
        deleted += len(chunk) - len(errors)
    print(f"Deleted: {deleted}, failed: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
