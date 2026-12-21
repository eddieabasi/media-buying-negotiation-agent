from app.crypto.signing import OfferSigner
from app.models.schemas import MessageType, NegotiationMessage, OfferTerms


def _message() -> NegotiationMessage:
    return NegotiationMessage(
        message_id="msg-1",
        type=MessageType.offer,
        from_agent="seller-northstar",
        terms=OfferTerms(
            cpm=30,
            impressions=100000,
            flight_start="2026-02-01",
            flight_end="2026-02-10",
            quality_score=80,
            brand_safety="premium",
            inventory_type="ctv",
            geo="US",
        ),
    )


def test_signature_round_trip():
    signer = OfferSigner("unit-test-key")
    signed = signer.sign_message(_message())
    assert signed.signature
    assert signer.verify_message(signed)


def test_tampered_offer_fails_verification():
    signer = OfferSigner("unit-test-key")
    signed = signer.sign_message(_message())
    tampered = signed.model_copy(
        update={"terms": signed.terms.model_copy(update={"cpm": 12})}
    )
    assert not signer.verify_message(tampered)


def test_missing_signature_is_rejected():
    signer = OfferSigner("unit-test-key")
    assert not signer.verify_message(_message())
