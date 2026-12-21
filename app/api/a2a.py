"""A2A negotiation profile: agent card, message/send, and tasks/get."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from app.agent.negotiation import NegotiationAgent, NegotiationError
from app.api.negotiate import get_agent, require_token
from app.models.schemas import NegotiateRequest

router = APIRouter()


@router.get("/.well-known/agent-card.json")
async def agent_card(request: Request) -> dict[str, Any]:
    base = str(request.base_url).rstrip("/")
    return {
        "name": "Media Buying Negotiation Agent",
        "description": "Negotiates media buying offers with accept, counter-offer, and walk-away decisions.",
        "url": f"{base}/a2a",
        "version": "0.1.0",
        "protocolVersion": "0.2.6",
        "capabilities": {"streaming": False, "pushNotifications": False},
        "defaultInputModes": ["application/json"],
        "defaultOutputModes": ["application/json"],
        "skills": [
            {
                "id": "negotiate-media-buy",
                "name": "Negotiate media buy",
                "description": "Evaluate an offer and reply with accept, counter-offer, or walk-away.",
                "tags": ["media-buying", "negotiation"],
            }
        ],
    }


@router.post("/a2a", dependencies=[Depends(require_token)])
async def a2a_rpc(
    payload: dict[str, Any],
    agent: NegotiationAgent = Depends(get_agent),
) -> dict[str, Any]:
    request_id = payload.get("id")
    method = payload.get("method")
    try:
        if method == "message/send":
            result = await _message_send(payload.get("params") or {}, agent)
        elif method == "tasks/get":
            result = await _tasks_get(payload.get("params") or {}, agent)
        else:
            return _rpc_error(request_id, -32601, f"Method {method} is not supported")
    except NegotiationError as exc:
        return _rpc_error(request_id, -32000, exc.detail, {"status_code": exc.status_code})
    except (KeyError, ValueError) as exc:
        return _rpc_error(request_id, -32602, str(exc))
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


async def _message_send(params: dict[str, Any], agent: NegotiationAgent) -> dict[str, Any]:
    message = params.get("message") or {}
    parts = message.get("parts") or []
    data = next((part.get("data") for part in parts if part.get("kind") == "data" and part.get("data")), None)
    if data is None:
        raise ValueError("message/send requires a data part with the negotiation envelope")
    response = await agent.handle(NegotiateRequest.model_validate(data))
    return _task_from_response(response.model_dump(mode="json"))


async def _tasks_get(params: dict[str, Any], agent: NegotiationAgent) -> dict[str, Any]:
    session_id = params.get("id")
    if not session_id:
        raise ValueError("tasks/get requires params.id")
    session = await agent.get_session(session_id)
    return {
        "id": session.session_id,
        "status": {"state": _task_state(session.status.value)},
        "history": [turn.model_dump(mode="json") for turn in session.turns],
        "metadata": {"outcome": session.outcome, "campaign_id": session.campaign.campaign_id},
    }


def _task_from_response(response: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": response["session_id"],
        "status": {"state": _task_state(response["status"])},
        "artifacts": [
            {
                "name": "negotiation-response",
                "parts": [{"kind": "data", "data": response}],
            }
        ],
    }


def _task_state(status: str) -> str:
    return {
        "open": "submitted",
        "countered": "input-required",
        "accepted": "completed",
        "walked_away": "completed",
        "rejected": "canceled",
    }.get(status, "unknown")


def _rpc_error(request_id: Any, code: int, message: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}
