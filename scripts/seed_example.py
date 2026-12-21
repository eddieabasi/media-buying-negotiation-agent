"""Run the README multi-turn negotiation against a local server or in process."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import clear_settings_cache
from app.main import app

ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN = json.loads((ROOT / "tests/fixtures/campaign.json").read_text())
STORY = json.loads((ROOT / "tests/fixtures/storyboard.json").read_text())


def main() -> None:
    clear_settings_cache()
    with TestClient(app) as client:
        session_id = None
        for index, turn in enumerate(STORY["turns"]):
            message = dict(turn["message"])
            payload = {"idempotency_key": turn["idempotency_key"], "message": message}
            if index == 0:
                payload["campaign"] = CAMPAIGN
            else:
                message["session_id"] = session_id
            response = client.post("/negotiate", json=payload)
            response.raise_for_status()
            body = response.json()
            session_id = body["session_id"]
            print(json.dumps(
                {
                    "turn": index + 1,
                    "decision": body["decision"],
                    "status": body["status"],
                    "rationale": body["rationale"],
                    "response_terms": body["response"].get("terms"),
                },
                indent=2,
            ))
        session = client.get(f"/sessions/{session_id}")
        session.raise_for_status()
        print(json.dumps({"session_id": session_id, "status": session.json()["status"]}, indent=2))


if __name__ == "__main__":
    main()
