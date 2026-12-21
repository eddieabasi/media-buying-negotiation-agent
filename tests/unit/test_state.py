import json
from pathlib import Path

import pytest

from app.agent.negotiation import NegotiationAgent, NegotiationError
from app.agent.strategy import MockStrategyModel
from app.crypto.signing import OfferSigner
from app.events.publisher import LogEventPublisher
from app.models.schemas import MessageType, NegotiateRequest, SessionStatus
from app.store.sessions import MemorySessionStore

CAMPAIGN = json.loads(Path("tests/fixtures/campaign.json").read_text())
STORY = json.loads(Path("tests/fixtures/storyboard.json").read_text())


def _agent() -> NegotiationAgent:
    return NegotiationAgent(
        MemorySessionStore(),
        MockStrategyModel(),
        OfferSigner("state-test-key"),
        LogEventPublisher(),
    )


@pytest.mark.asyncio
async def test_session_moves_from_counter_to_accept():
    agent = _agent()
    first = STORY["turns"][0]
    opened = await agent.handle(
        NegotiateRequest.model_validate({"campaign": CAMPAIGN, "message": first["message"]})
    )
    assert opened.status == SessionStatus.countered

    second = STORY["turns"][1]
    second_message = dict(second["message"])
    second_message["session_id"] = opened.session_id
    closed = await agent.handle(NegotiateRequest.model_validate({"message": second_message}))
    assert closed.status == SessionStatus.accepted

    session = await agent.get_session(opened.session_id)
    assert len(session.turns) == 2
    assert session.outcome


@pytest.mark.asyncio
async def test_terminal_session_rejects_another_turn():
    agent = _agent()
    first = STORY["turns"][0]
    opened = await agent.handle(
        NegotiateRequest.model_validate({"campaign": CAMPAIGN, "message": first["message"]})
    )
    second_message = dict(STORY["turns"][1]["message"])
    second_message["session_id"] = opened.session_id
    await agent.handle(NegotiateRequest.model_validate({"message": second_message}))

    with pytest.raises(NegotiationError) as exc:
        await agent.handle(NegotiateRequest.model_validate({"message": second_message}))
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_peer_accept_requires_outstanding_counter():
    agent = _agent()
    opened = await agent.handle(
        NegotiateRequest.model_validate(
            {"campaign": CAMPAIGN, "message": STORY["turns"][0]["message"]}
        )
    )
    accepted = await agent.handle(
        NegotiateRequest.model_validate(
            {
                "message": {
                    "message_id": "seller-accept-1",
                    "session_id": opened.session_id,
                    "type": MessageType.accept.value,
                    "from_agent": "seller-northstar",
                }
            }
        )
    )
    assert accepted.status == SessionStatus.accepted
    assert accepted.response.type == MessageType.accept
