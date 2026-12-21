"""
Ops alerts for trig lists reaching their size cap.

Lists hold at most MAX_ITEMS_PER_LIST trigs. When a member tries to add more,
the extra trigs are refused and OPS_EMAIL is told, so the cap can be reviewed:
one email per list every ALERT_WINDOW_SECONDS, and at most
CAP_ALERT_EMAILS_PER_DAY a day across all lists. Both are counted in Redis so
the caps hold across tasks. Without Redis no email is sent (the breach is still
logged), as with the tile limit alerts: an unbounded email loop is worse than
a missed alert.
"""

import json
from datetime import datetime, timezone

from redis.exceptions import RedisError

from api.core.config import settings
from api.core.logging import get_logger
from api.crud.trig_list import MAX_ITEMS_PER_LIST
from api.services.cache_service import get_redis_client

logger = get_logger(__name__)

ALERT_WINDOW_SECONDS = 7 * 24 * 60 * 60
CAP_ALERT_EMAILS_PER_DAY = 5
_DAY_SECONDS = 24 * 60 * 60


def alert_list_cap_breach(
    *,
    list_id: int,
    list_name: str,
    owner_id: int,
    owner_name: str,
    actor_id: int,
    refused: int,
    source: str,
) -> None:
    """
    Log a list cap breach and, within the rate limits, email OPS_EMAIL.

    ``refused`` is how many trigs could not be added; ``source`` names the
    route. Errors are logged, never raised: an alert must not change the
    response.
    """
    logger.warning(
        json.dumps(
            {
                "event": "trig_list_cap_breached",
                "list_id": list_id,
                "owner_id": owner_id,
                "actor_id": actor_id,
                "refused": refused,
                "limit": MAX_ITEMS_PER_LIST,
                "source": source,
            }
        )
    )

    client = get_redis_client()
    if client is None:
        return
    prefix = f"fastapi:{settings.ENVIRONMENT}:lists:cap_alerts"
    try:
        if not client.set(
            f"{prefix}:list:{list_id}", 1, nx=True, ex=ALERT_WINDOW_SECONDS
        ):
            return  # this list was reported recently
        # Create the counter with its expiry first; INCR keeps the TTL
        client.set(f"{prefix}:sent", 0, nx=True, ex=_DAY_SECONDS)
        sent = int(client.incr(f"{prefix}:sent"))  # type: ignore[arg-type]
    except (RedisError, ValueError, TypeError) as e:
        logger.error(f"List cap alert bookkeeping failed: {e}")
        return

    if sent > CAP_ALERT_EMAILS_PER_DAY:
        logger.warning(
            json.dumps(
                {
                    "event": "trig_list_cap_alert_suppressed",
                    "list_id": list_id,
                    "emails_in_window": sent - 1,
                }
            )
        )
        return

    try:
        _send_cap_breach_email(
            list_id=list_id,
            list_name=list_name,
            owner_id=owner_id,
            owner_name=owner_name,
            actor_id=actor_id,
            refused=refused,
            source=source,
            sent=sent,
        )
    except Exception as e:  # pragma: no cover - defensive
        logger.error(f"List cap alert email failed: {e}")


def _send_cap_breach_email(
    *,
    list_id: int,
    list_name: str,
    owner_id: int,
    owner_name: str,
    actor_id: int,
    refused: int,
    source: str,
    sent: int,
) -> None:
    from api.services.email_service import email_service

    env = settings.ENVIRONMENT
    env_prefix = "" if env == "production" else f"[{env}] "
    # Member-chosen: keep it to one line for the subject
    list_name = " ".join(list_name.split())[:100]
    lines = [
        f"A member tried to put more than {MAX_ITEMS_PER_LIST} trigs on a list.",
        "",
        f"Environment: {env}",
        f"List: {list_name} (id {list_id})",
        f"Owner: {owner_name} (user id {owner_id})",
    ]
    if actor_id != owner_id:
        lines.append(f"Added by: user id {actor_id} (a publicly editable list)")
    lines += [
        f"Trigs refused: {refused}",
        f"Route: {source}",
        f"Time (UTC): {datetime.now(timezone.utc).isoformat()}",
        "",
        "The refused trigs were not added. The cap is MAX_ITEMS_PER_LIST in",
        "api/crud/trig_list.py. You are told about each list once a week.",
        "",
        f"This is alert {sent} of at most {CAP_ALERT_EMAILS_PER_DAY} in 24 hours.",
    ]
    if sent == CAP_ALERT_EMAILS_PER_DAY:
        lines.append(
            "Further breaches in this window are only logged "
            "(event trig_list_cap_alert_suppressed)."
        )
    ok = email_service.send_contact_email(
        to_email=settings.OPS_EMAIL,
        reply_to="contact@trigpointing.uk",
        subject=f"{env_prefix}Trig list cap reached: {list_name} ({owner_name})",
        message="\n".join(lines),
        name="TrigpointingUK list limits",
    )
    if not ok:
        logger.error("Failed to send list cap alert email")
