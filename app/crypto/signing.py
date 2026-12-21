"""HMAC signatures for negotiation offers.

The signing key stays in this module. Callers pass message payloads in and
receive signatures out. The key is never logged or returned.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from app.models.schemas import NegotiationMessage, message_signing_payload


class OfferSigner:
    def __init__(self, signing_key: str) -> None:
        if not signing_key:
            raise ValueError("signing key is required")
        self._key = signing_key.encode("utf-8")

    def sign_payload(self, payload: dict[str, Any]) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hmac.new(self._key, canonical, hashlib.sha256).hexdigest()

    def sign_message(self, message: NegotiationMessage) -> NegotiationMessage:
        signature = self.sign_payload(message_signing_payload(message))
        return message.model_copy(update={"signature": signature})

    def verify_message(self, message: NegotiationMessage) -> bool:
        if not message.signature:
            return False
        expected = self.sign_payload(message_signing_payload(message))
        return hmac.compare_digest(expected, message.signature)
