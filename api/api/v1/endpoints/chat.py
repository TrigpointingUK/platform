"""
Chat endpoint — SSE streaming responses from the RAG chat agent.
"""

import json
import logging
import time

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from api.api.deps import require_admin
from api.core.config import settings
from api.db.database import get_db
from api.models.user import User
from api.services.chat.agent import stream_response

logger = logging.getLogger(__name__)

router = APIRouter()


class ChatMessage(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage]


# Simple in-memory rate limiter: max requests per user per minute.
# Keyed on the authenticated user, not X-Forwarded-For, which clients can set.
_rate_limits: dict[str, list[float]] = {}
MAX_REQUESTS_PER_MINUTE = 10


def _check_rate_limit(key: str) -> bool:
    now = time.time()
    window = _rate_limits.setdefault(key, [])
    # Remove entries older than 60 seconds
    _rate_limits[key] = [t for t in window if now - t < 60]
    if len(_rate_limits[key]) >= MAX_REQUESTS_PER_MINUTE:
        return False
    _rate_limits[key].append(now)
    return True


@router.post("")
async def chat(
    body: ChatRequest,
    current_user: User = Depends(require_admin()),
    db: Session = Depends(get_db),
):
    """Stream a chat response as Server-Sent Events.

    Admin only: the Text-to-SQL tool can reach tables holding personal data.
    """
    if not settings.OPENAI_API_KEY:
        return StreamingResponse(
            iter(
                [
                    'data: {"type":"error","message":"Chat is not configured (missing OPENAI_API_KEY)."}\n\n'
                ]
            ),
            media_type="text/event-stream",
            status_code=503,
        )

    if not _check_rate_limit(f"user:{current_user.id}"):
        return StreamingResponse(
            iter(
                [
                    'data: {"type":"error","message":"Rate limit exceeded. Please wait a moment."}\n\n'
                ]
            ),
            media_type="text/event-stream",
            status_code=429,
        )

    messages = [{"role": m.role, "content": m.content} for m in body.messages]

    def event_stream():
        try:
            for event in stream_response(messages, db):
                if event["type"] == "keepalive":
                    # SSE comment: keeps proxies from timing out, ignored by clients.
                    yield ": keepalive\n\n"
                else:
                    yield f"data: {json.dumps(event)}\n\n"
        except Exception as exc:
            logger.exception("SSE stream error")
            yield f'data: {json.dumps({"type": "error", "message": str(exc)})}\n\n'

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
