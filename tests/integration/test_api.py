import json
from pathlib import Path

CAMPAIGN = json.loads(Path("tests/fixtures/campaign.json").read_text())
OPENING = json.loads(Path("tests/fixtures/storyboard.json").read_text())["turns"][0]


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["store"] == "memory"
    assert body["gemini"] == "mock-gemini"


def test_negotiate_opening_offer(client):
    response = client.post(
        "/negotiate",
        json={
            "idempotency_key": "api-turn-1",
            "campaign": CAMPAIGN,
            "message": OPENING["message"],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["decision"] == "counter"
    assert body["response"]["signature"]
    assert body["response"]["terms"]["cpm"] <= CAMPAIGN["max_cpm"]

    replay = client.post(
        "/negotiate",
        json={
            "idempotency_key": "api-turn-1",
            "campaign": CAMPAIGN,
            "message": OPENING["message"],
        },
    )
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert replay.json()["session_id"] == body["session_id"]

    session = client.get(f"/sessions/{body['session_id']}")
    assert session.status_code == 200
    assert session.json()["status"] == "countered"
    assert len(session.json()["turns"]) == 1


def test_offers_alias_and_missing_session(client):
    response = client.post(
        "/offers",
        json={"campaign": CAMPAIGN, "message": OPENING["message"]},
    )
    assert response.status_code == 200
    missing = client.get("/sessions/does-not-exist")
    assert missing.status_code == 404


def test_invalid_signature_is_rejected(client):
    message = dict(OPENING["message"])
    message["signature"] = "00" * 32
    response = client.post("/negotiate", json={"campaign": CAMPAIGN, "message": message})
    assert response.status_code == 401


def test_agent_card_and_a2a_send(client):
    card = client.get("/.well-known/agent-card.json")
    assert card.status_code == 200
    assert card.json()["url"].endswith("/a2a")

    response = client.post(
        "/a2a",
        json={
            "jsonrpc": "2.0",
            "id": "a2a-1",
            "method": "message/send",
            "params": {
                "message": {
                    "role": "user",
                    "messageId": "a2a-offer-1",
                    "parts": [
                        {
                            "kind": "data",
                            "data": {"campaign": CAMPAIGN, "message": OPENING["message"]},
                        }
                    ],
                }
            },
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["result"]["status"]["state"] == "input-required"
    session_id = body["result"]["id"]

    task = client.post(
        "/a2a",
        json={"jsonrpc": "2.0", "id": "a2a-2", "method": "tasks/get", "params": {"id": session_id}},
    )
    assert task.status_code == 200
    assert task.json()["result"]["id"] == session_id
