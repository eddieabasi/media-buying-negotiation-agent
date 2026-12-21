"""Negotiation HTTP API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from app.agent.negotiation import NegotiationAgent, NegotiationError
from app.config import Settings
from app.models.schemas import HealthResponse, NegotiateRequest, NegotiateResponse, NegotiationSession

router = APIRouter()


def get_agent(request: Request) -> NegotiationAgent:
    return request.app.state.agent


def get_settings_from_app(request: Request) -> Settings:
    return request.app.state.settings


def require_token(
    request: Request,
    authorization: str | None = Header(default=None),
    x_api_token: str | None = Header(default=None, alias="X-Api-Token"),
) -> None:
    settings: Settings = request.app.state.settings
    expected = settings.negotiation_api_token
    if not expected:
        return
    presented = x_api_token
    if authorization and authorization.lower().startswith("bearer "):
        presented = authorization.split(" ", 1)[1].strip()
    if presented != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing API token")


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    settings: Settings = request.app.state.settings
    publisher = request.app.state.publisher
    return HealthResponse(
        status="ok",
        store=settings.session_store,
        gemini=settings.gemini_name,
        pubsub=publisher.name,
    )


@router.post("/negotiate", response_model=NegotiateResponse, dependencies=[Depends(require_token)])
@router.post("/offers", response_model=NegotiateResponse, dependencies=[Depends(require_token)])
async def negotiate(
    payload: NegotiateRequest,
    agent: NegotiationAgent = Depends(get_agent),
) -> NegotiateResponse:
    try:
        return await agent.handle(payload)
    except NegotiationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/sessions/{session_id}", response_model=NegotiationSession, dependencies=[Depends(require_token)])
async def get_session(
    session_id: str,
    agent: NegotiationAgent = Depends(get_agent),
) -> NegotiationSession:
    try:
        return await agent.get_session(session_id)
    except NegotiationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
