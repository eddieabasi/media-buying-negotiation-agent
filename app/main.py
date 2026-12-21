"""FastAPI application entrypoint."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.agent.negotiation import NegotiationAgent
from app.agent.strategy import build_strategy_model
from app.api.a2a import router as a2a_router
from app.api.negotiate import router as negotiate_router
from app.config import Settings, get_settings
from app.crypto.signing import OfferSigner
from app.events.publisher import build_publisher
from app.store.postgres import PostgresSessionStore
from app.store.sessions import MemorySessionStore, SessionStore

logger = logging.getLogger("negotiation")


def configure_logging(settings: Settings) -> None:
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


async def build_store(settings: Settings) -> SessionStore:
    if settings.session_store == "postgres":
        if not settings.database_url:
            raise RuntimeError("DATABASE_URL is required when SESSION_STORE=postgres")
        return await PostgresSessionStore.connect(settings.database_url)
    return MemorySessionStore()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings)
    store = await build_store(settings)
    strategy = build_strategy_model(settings)
    publisher = build_publisher(settings)
    signer = OfferSigner(settings.negotiation_signing_key)
    app.state.settings = settings
    app.state.store = store
    app.state.publisher = publisher
    app.state.agent = NegotiationAgent(
        store,
        strategy,
        signer,
        publisher,
        require_inbound_signature=settings.app_env == "production",
    )
    if settings.app_env != "production" and not os.environ.get("NEGOTIATION_SIGNING_KEY"):
        logger.warning("Using an ephemeral local signing key; signatures will not survive a restart")
    logger.info(
        "negotiation agent ready store=%s gemini=%s pubsub=%s",
        settings.session_store,
        settings.gemini_name,
        publisher.name,
    )
    yield
    await store.close()


app = FastAPI(
    title="Media Buying Negotiation Agent",
    version="0.1.0",
    lifespan=lifespan,
)
app.include_router(negotiate_router)
app.include_router(a2a_router)
