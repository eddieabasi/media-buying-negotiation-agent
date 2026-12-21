"""Structured audit logging for offers and decisions."""

from __future__ import annotations

import json
import logging
from typing import Any

from app.store.sessions import SessionStore

logger = logging.getLogger("negotiation.audit")


async def record_audit(
    store: SessionStore,
    session_id: str | None,
    event_type: str,
    payload: dict[str, Any],
) -> None:
    safe_payload = _redact(payload)
    await store.write_audit(session_id, event_type, safe_payload)
    logger.info(
        "audit event=%s session=%s payload=%s",
        event_type,
        session_id,
        json.dumps(safe_payload, default=str),
    )


def _redact(payload: dict[str, Any]) -> dict[str, Any]:
    blocked = {"signature", "signing_key", "api_token", "authorization"}
    return {key: value for key, value in payload.items() if key not in blocked}
