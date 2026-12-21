"""Session store protocol and in-memory implementation."""

from __future__ import annotations

import asyncio
from typing import Any, Protocol

from app.models.schemas import NegotiationSession, NegotiateResponse, utc_now


class SessionStore(Protocol):
    async def get_session(self, session_id: str) -> NegotiationSession | None: ...

    async def save_session(self, session: NegotiationSession) -> None: ...

    async def get_idempotent(self, key: str) -> NegotiateResponse | None: ...

    async def save_idempotent(self, key: str, response: NegotiateResponse) -> None: ...

    async def write_audit(self, session_id: str | None, event_type: str, payload: dict[str, Any]) -> None: ...

    async def close(self) -> None: ...


class MemorySessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, NegotiationSession] = {}
        self._idempotency: dict[str, NegotiateResponse] = {}
        self.audit_events: list[dict[str, Any]] = []
        self._lock = asyncio.Lock()

    async def get_session(self, session_id: str) -> NegotiationSession | None:
        async with self._lock:
            session = self._sessions.get(session_id)
            return session.model_copy(deep=True) if session else None

    async def save_session(self, session: NegotiationSession) -> None:
        async with self._lock:
            self._sessions[session.session_id] = session.model_copy(deep=True)

    async def get_idempotent(self, key: str) -> NegotiateResponse | None:
        async with self._lock:
            response = self._idempotency.get(key)
            return response.model_copy(deep=True) if response else None

    async def save_idempotent(self, key: str, response: NegotiateResponse) -> None:
        async with self._lock:
            self._idempotency[key] = response.model_copy(deep=True)

    async def write_audit(self, session_id: str | None, event_type: str, payload: dict[str, Any]) -> None:
        async with self._lock:
            self.audit_events.append(
                {
                    "session_id": session_id,
                    "event_type": event_type,
                    "payload": payload,
                    "created_at": utc_now().isoformat(),
                }
            )

    async def close(self) -> None:
        return None
