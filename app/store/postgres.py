"""Cloud SQL / PostgreSQL session store."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import asyncpg

from app.models.schemas import NegotiationSession, NegotiateResponse, utc_now

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


class PostgresSessionStore:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    @classmethod
    async def connect(cls, database_url: str) -> PostgresSessionStore:
        pool = await asyncpg.create_pool(database_url, min_size=1, max_size=5)
        store = cls(pool)
        await store.initialize()
        return store

    async def initialize(self) -> None:
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        async with self._pool.acquire() as connection:
            await connection.execute(schema)

    async def get_session(self, session_id: str) -> NegotiationSession | None:
        async with self._pool.acquire() as connection:
            row = await connection.fetchrow(
                "SELECT id, status, campaign, outcome, created_at, updated_at FROM negotiation_sessions WHERE id = $1",
                session_id,
            )
            if row is None:
                return None
            turns = await connection.fetch(
                """
                SELECT turn_index, inbound, decision, outbound, created_at
                FROM negotiation_turns
                WHERE session_id = $1
                ORDER BY turn_index
                """,
                session_id,
            )
        return NegotiationSession.model_validate(
            {
                "session_id": row["id"],
                "status": row["status"],
                "campaign": _json(row["campaign"]),
                "outcome": row["outcome"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "turns": [
                    {
                        "turn_index": turn["turn_index"],
                        "inbound": _json(turn["inbound"]),
                        "decision": _json(turn["decision"]),
                        "outbound": _json(turn["outbound"]) if turn["outbound"] else None,
                        "created_at": turn["created_at"],
                    }
                    for turn in turns
                ],
            }
        )

    async def save_session(self, session: NegotiationSession) -> None:
        async with self._pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    INSERT INTO negotiation_sessions (id, status, campaign, outcome, created_at, updated_at)
                    VALUES ($1, $2, $3::jsonb, $4, $5, $6)
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status,
                        campaign = EXCLUDED.campaign,
                        outcome = EXCLUDED.outcome,
                        updated_at = EXCLUDED.updated_at
                    """,
                    session.session_id,
                    session.status.value,
                    json.dumps(session.campaign.model_dump(mode="json")),
                    session.outcome,
                    session.created_at,
                    session.updated_at,
                )
                for turn in session.turns:
                    await connection.execute(
                        """
                        INSERT INTO negotiation_turns (
                            id, session_id, turn_index, inbound, decision, outbound, created_at
                        )
                        VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, $6::jsonb, $7)
                        ON CONFLICT (session_id, turn_index) DO UPDATE SET
                            inbound = EXCLUDED.inbound,
                            decision = EXCLUDED.decision,
                            outbound = EXCLUDED.outbound
                        """,
                        f"{session.session_id}:{turn.turn_index}",
                        session.session_id,
                        turn.turn_index,
                        json.dumps(turn.inbound.model_dump(mode="json")),
                        json.dumps(turn.decision.model_dump(mode="json")),
                        json.dumps(turn.outbound.model_dump(mode="json")) if turn.outbound else None,
                        turn.created_at,
                    )

    async def get_idempotent(self, key: str) -> NegotiateResponse | None:
        async with self._pool.acquire() as connection:
            row = await connection.fetchrow(
                "SELECT response FROM idempotency_keys WHERE key = $1",
                key,
            )
        if row is None:
            return None
        return NegotiateResponse.model_validate(_json(row["response"]))

    async def save_idempotent(self, key: str, response: NegotiateResponse) -> None:
        async with self._pool.acquire() as connection:
            await connection.execute(
                """
                INSERT INTO idempotency_keys (key, response, created_at)
                VALUES ($1, $2::jsonb, $3)
                ON CONFLICT (key) DO NOTHING
                """,
                key,
                json.dumps(response.model_dump(mode="json")),
                utc_now(),
            )

    async def write_audit(self, session_id: str | None, event_type: str, payload: dict[str, Any]) -> None:
        async with self._pool.acquire() as connection:
            await connection.execute(
                """
                INSERT INTO audit_events (id, session_id, event_type, payload, created_at)
                VALUES ($1, $2, $3, $4::jsonb, $5)
                """,
                str(uuid4()),
                session_id,
                event_type,
                json.dumps(payload),
                utc_now(),
            )

    async def close(self) -> None:
        await self._pool.close()


def _json(value: Any) -> Any:
    if isinstance(value, str):
        return json.loads(value)
    return value
