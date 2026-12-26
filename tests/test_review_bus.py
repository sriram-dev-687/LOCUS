"""Check real recorded proposals against private copies of the human review store."""

import hmac
import json
import secrets
import time
from urllib.parse import urlencode

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from core.graph import ROOT
from integrations import review_bus
from ui import app as desk


@pytest.fixture
def review(tmp_path, monkeypatch):
    monkeypatch.setattr(desk, "OUT", tmp_path)
    name = "harbor-27"
    snapshot = json.loads(
        (ROOT / "eval/results/reviews" / name / "report.json").read_bytes()
    )
    folder = tmp_path / name
    folder.mkdir()
    for key in ("package", "trace", "responses"):
        (folder / (key + ".json")).write_text(
            json.dumps(snapshot[key]), encoding="utf8"
        )
    monkeypatch.setenv("LOCUS_REVIEW_URL", "https://desk.example.org")
    return name, desk.approval(name)["revision"]


def test_signed_review_and_handoff(review, monkeypatch):
    name, revision = review
    secret = secrets.token_urlsafe(36)
    for field, value in {
        "TEAM": "workspace",
        "CHANNEL": "reviews",
        "REVIEWERS": "reviewer",
        "SIGNING_SECRET": secret,
    }.items():
        monkeypatch.setenv("LOCUS_SLACK_" + field, value)
    preview = json.loads(review_bus.notify(name, "slack", False, True))
    button = preview["blocks"][1]["elements"][1]
    assert button["action_id"] == "approve" and revision in button["value"]
    assert "Action.OpenUrl" in review_bus.notify(name, "teams", False, False)
    with pytest.raises(HTTPException):
        review_bus.approved(name, revision)

    def click(client, user, age=0):
        data = urlencode(
            {
                "payload": json.dumps(
                    {
                        "type": "block_actions",
                        "team": {"id": "workspace"},
                        "channel": {"id": "reviews"},
                        "user": {"id": user},
                        "actions": [button],
                    }
                )
            }
        ).encode()
        ts = str(int(time.time()) - age)
        signature = (
            "v0="
            + hmac.digest(
                secret.encode(), b"v0:" + ts.encode() + b":" + data, "sha256"
            ).hex()
        )
        return client.post(
            "/slack/actions",
            content=data,
            headers={"x-slack-signature": signature, "x-slack-request-timestamp": ts},
        )

    with TestClient(review_bus.slack_app()) as client:
        assert click(client, "other").status_code == 403
        assert click(client, "reviewer", 600).status_code == 401
        assert click(client, "reviewer").status_code == 200
        assert click(client, "reviewer").status_code == 409
    with pytest.raises(HTTPException):
        review_bus.approved(name, "0" * 64)
    result = review_bus.approved(name, revision)
    assert result["decision"]["scope"] == "proposal" and not result["applied"]
    assert result["package"]["status"] == "AWAITING_HUMAN_DECISION"
    token = secrets.token_urlsafe(36)
    monkeypatch.setenv("LOCUS_AGENT_TOKEN", token)
    monkeypatch.setenv("LOCUS_AGENT_URL", "https://agent.example.org")
    monkeypatch.delenv("LOCUS_JWT_PUBLIC_KEY", raising=False)
    with TestClient(review_bus.agent_app()) as client:
        body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "message/send",
            "params": {
                "message": {
                    "role": "user",
                    "parts": [
                        {
                            "kind": "data",
                            "data": {"incident_id": name, "revision": revision},
                        }
                    ],
                }
            },
        }
        assert client.post("/a2a", json=body).status_code == 401
        response = client.post(
            "/a2a", headers={"Authorization": "Bearer " + token}, json=body
        )
        assert response.json()["result"]["parts"][0]["data"] == result
