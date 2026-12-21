"""Multi-turn negotiation orchestration and session state transitions."""

from __future__ import annotations

import logging
from uuid import uuid4

from app.agent.strategy import StrategyModel, guard_decision
from app.audit.logger import record_audit
from app.crypto.signing import OfferSigner
from app.events.publisher import EventPublisher
from app.models.schemas import (
    TERMINAL_STATUSES,
    CampaignConstraints,
    DecisionAction,
    MessageType,
    NegotiateRequest,
    NegotiateResponse,
    NegotiationMessage,
    NegotiationSession,
    NegotiationTurn,
    SessionStatus,
    utc_now,
)
from app.store.sessions import SessionStore

logger = logging.getLogger("negotiation.agent")

AGENT_ID = "media-buying-negotiation-agent"


class NegotiationError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class NegotiationAgent:
    def __init__(
        self,
        store: SessionStore,
        strategy: StrategyModel,
        signer: OfferSigner,
        publisher: EventPublisher,
        *,
        require_inbound_signature: bool = False,
    ) -> None:
        self.store = store
        self.strategy = strategy
        self.signer = signer
        self.publisher = publisher
        self.require_inbound_signature = require_inbound_signature

    async def handle(self, request: NegotiateRequest) -> NegotiateResponse:
        if request.idempotency_key:
            cached = await self.store.get_idempotent(request.idempotency_key)
            if cached is not None:
                return cached.model_copy(update={"replayed": True})

        message = request.message
        if message.signature and not self.signer.verify_message(message):
            await record_audit(
                self.store,
                message.session_id,
                "signature_rejected",
                {"message_id": message.message_id, "from_agent": message.from_agent},
            )
            raise NegotiationError(401, "Offer signature is invalid")
        if self.require_inbound_signature and not message.signature:
            raise NegotiationError(401, "Offer signature is required")

        session = await self._load_or_open(request)
        if session.status in TERMINAL_STATUSES:
            raise NegotiationError(409, f"Session {session.session_id} is already {session.status.value}")

        if message.type in {MessageType.accept, MessageType.reject, MessageType.walk_away}:
            response = await self._close_from_peer(session, message)
        elif message.type in {MessageType.offer, MessageType.counter_offer}:
            response = await self._evaluate_offer(session, message)
        else:
            raise NegotiationError(422, f"Unsupported message type {message.type}")

        if request.idempotency_key:
            await self.store.save_idempotent(request.idempotency_key, response)
        return response

    async def get_session(self, session_id: str) -> NegotiationSession:
        session = await self.store.get_session(session_id)
        if session is None:
            raise NegotiationError(404, f"Session {session_id} was not found")
        return session

    async def _load_or_open(self, request: NegotiateRequest) -> NegotiationSession:
        message = request.message
        if message.session_id:
            session = await self.store.get_session(message.session_id)
            if session is None:
                raise NegotiationError(404, f"Session {message.session_id} was not found")
            return session
        if request.campaign is None:
            raise NegotiationError(422, "campaign is required to start a negotiation")
        now = utc_now()
        session = NegotiationSession(
            session_id=str(uuid4()),
            status=SessionStatus.open,
            campaign=request.campaign,
            created_at=now,
            updated_at=now,
        )
        await self.store.save_session(session)
        await record_audit(
            self.store,
            session.session_id,
            "session_opened",
            {"campaign_id": request.campaign.campaign_id, "from_agent": message.from_agent},
        )
        return session

    async def _evaluate_offer(
        self,
        session: NegotiationSession,
        message: NegotiationMessage,
    ) -> NegotiateResponse:
        assert message.terms is not None
        raw = await self.strategy.decide(session.campaign, message.terms, session.turns)
        decision = guard_decision(raw, session.campaign, message.terms, session.turns)
        outbound = self._outbound_for(session, message, decision)
        status = {
            DecisionAction.accept: SessionStatus.accepted,
            DecisionAction.counter: SessionStatus.countered,
            DecisionAction.walk_away: SessionStatus.walked_away,
        }[decision.action]
        return await self._commit_turn(session, message, decision, outbound, status)

    async def _close_from_peer(
        self,
        session: NegotiationSession,
        message: NegotiationMessage,
    ) -> NegotiateResponse:
        if message.type == MessageType.accept:
            if session.status != SessionStatus.countered or not session.turns:
                raise NegotiationError(409, "A peer accept requires an outstanding counter-offer")
            last_terms = session.turns[-1].outbound.terms if session.turns[-1].outbound else None
            decision_action = DecisionAction.accept
            status = SessionStatus.accepted
            rationale = message.rationale or "Peer accepted the counter-offer."
            outbound_type = MessageType.accept
            terms = last_terms
        else:
            decision_action = DecisionAction.walk_away
            status = (
                SessionStatus.rejected
                if message.type == MessageType.reject
                else SessionStatus.walked_away
            )
            rationale = message.rationale or f"Peer sent {message.type.value}."
            outbound_type = MessageType.walk_away
            terms = None

        from app.models.schemas import StrategyDecision

        decision = StrategyDecision(
            action=decision_action,
            terms=terms,
            rationale=rationale,
            model=self.strategy.name,
        )
        outbound = self.signer.sign_message(
            NegotiationMessage(
                message_id=str(uuid4()),
                session_id=session.session_id,
                type=outbound_type,
                from_agent=AGENT_ID,
                to_agent=message.from_agent,
                terms=terms,
                rationale=rationale,
                created_at=utc_now(),
            )
        )
        return await self._commit_turn(session, message, decision, outbound, status)

    def _outbound_for(self, session, message, decision) -> NegotiationMessage:
        outbound_type = {
            DecisionAction.accept: MessageType.accept,
            DecisionAction.counter: MessageType.counter_offer,
            DecisionAction.walk_away: MessageType.walk_away,
        }[decision.action]
        terms = message.terms if decision.action == DecisionAction.accept else decision.terms
        return self.signer.sign_message(
            NegotiationMessage(
                message_id=str(uuid4()),
                session_id=session.session_id,
                type=outbound_type,
                from_agent=AGENT_ID,
                to_agent=message.from_agent,
                terms=terms,
                rationale=decision.rationale,
                created_at=utc_now(),
            )
        )

    async def _commit_turn(
        self,
        session: NegotiationSession,
        inbound: NegotiationMessage,
        decision,
        outbound: NegotiationMessage,
        status: SessionStatus,
    ) -> NegotiateResponse:
        turn = NegotiationTurn(
            turn_index=len(session.turns) + 1,
            inbound=inbound.model_copy(update={"session_id": session.session_id}),
            decision=decision,
            outbound=outbound,
            created_at=utc_now(),
        )
        session.turns.append(turn)
        session.status = status
        session.updated_at = utc_now()
        if status in TERMINAL_STATUSES:
            session.outcome = decision.rationale
        await self.store.save_session(session)
        await record_audit(
            self.store,
            session.session_id,
            "decision",
            {
                "turn_index": turn.turn_index,
                "inbound_type": inbound.type.value,
                "action": decision.action.value,
                "status": status.value,
                "model": decision.model,
                "rationale": decision.rationale,
            },
        )
        await self.publisher.publish(
            {
                "session_id": session.session_id,
                "turn_index": turn.turn_index,
                "status": status.value,
                "action": decision.action.value,
            }
        )
        logger.info(
            "session=%s turn=%s action=%s status=%s",
            session.session_id,
            turn.turn_index,
            decision.action.value,
            status.value,
        )
        return NegotiateResponse(
            session_id=session.session_id,
            status=status,
            decision=decision.action,
            rationale=decision.rationale,
            response=outbound,
            violations=decision.violations,
            model=decision.model,
        )
