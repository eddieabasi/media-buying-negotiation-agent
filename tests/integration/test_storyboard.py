import json
from pathlib import Path

CAMPAIGN = json.loads(Path("tests/fixtures/campaign.json").read_text())
STORY = json.loads(Path("tests/fixtures/storyboard.json").read_text())


def test_multi_turn_storyboard_accepts_after_counter(client):
    session_id = None
    last = None
    for index, turn in enumerate(STORY["turns"]):
        message = dict(turn["message"])
        payload = {
            "idempotency_key": turn["idempotency_key"],
            "message": message,
        }
        if index == 0:
            payload["campaign"] = CAMPAIGN
        else:
            message["session_id"] = session_id
        response = client.post("/negotiate", json=payload)
        assert response.status_code == 200, response.text
        last = response.json()
        assert last["decision"] == turn["expect_decision"]
        assert last["status"] == turn["expect_status"]
        session_id = last["session_id"]

    session = client.get(f"/sessions/{session_id}").json()
    assert session["status"] == "accepted"
    assert len(session["turns"]) == 2
    assert session["turns"][0]["decision"]["action"] == "counter"
    assert session["turns"][1]["decision"]["action"] == "accept"
    assert last["response"]["type"] == "accept"
