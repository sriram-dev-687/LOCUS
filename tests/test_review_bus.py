"""Check real recorded proposals against private copies of the human review store."""

import hmac
import json
import os
import secrets
import sys
import time
from urllib.parse import urlencode

import pytest
from fastapi import BackgroundTasks, HTTPException
from fastapi.testclient import TestClient

from core import cli
from core.graph import ROOT
from integrations import review_bus, slack_config, slack_notice
from ui import app as desk


def test_plain_slack_setup_and_preview(review, tmp_path, monkeypatch, capsys):
    name, _ = review
    path = tmp_path / ".env.slack"
    monkeypatch.setattr(slack_config, "FILE", path)
    env = {k: v for k, v in os.environ.items() if k not in slack_config.FIELDS}
    monkeypatch.setattr(os, "environ", env)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    webhook = "https://hooks.slack.com/services/TLOCAL/BTEST/" + secrets.token_urlsafe()
    monkeypatch.setattr(slack_config, "getpass", lambda _: webhook)
    monkeypatch.setattr(sys, "argv", ["locus", "slack", "--setup-notifications"])
    cli.main()
    assert slack_config.read_file() == {
        slack_config.WEBHOOK: webhook,
        slack_config.AUTO: "1",
    }
    monkeypatch.setattr(sys, "argv", ["locus", "slack", "--check"])
    cli.main()
    output = capsys.readouterr()
    assert "automatic notifications only" in output.out
    assert webhook not in output.out + output.err
    monkeypatch.setattr(sys, "argv", ["locus", "notify", "slack", name])
    cli.main()
    notice = json.loads(capsys.readouterr().out)
    (section,) = notice["blocks"]
    assert section["text"]["type"] == "plain_text" and name in section["text"]["text"]
    assert all(
        word not in str(notice)
        for word in ("http", "action_id", "button", "approve", "reject")
    )
    assert desk.approval(name)["decision"] is None


def test_automatic_notice_disabled_by_default(review, monkeypatch):
    name, _ = review
    monkeypatch.delenv(slack_config.AUTO, raising=False)
    monkeypatch.setenv(slack_config.WEBHOOK, "https://example.invalid")
    package = desk.load_package(desk.package_file(name))
    # A webhook for manual notifications must not opt into automatic delivery.
    queue = BackgroundTasks()
    slack_notice.schedule(queue, package)
    assert not queue.tasks
    with pytest.raises(ValueError, match="incoming webhook"):
        slack_notice.send(slack_notice.message(name, "MEDIUM"))


def test_local_slack_setup_and_check(tmp_path, monkeypatch, capsys):
    path = tmp_path / ".env.slack"
    monkeypatch.setattr(slack_config, "FILE", path)
    env = {k: v for k, v in os.environ.items() if k not in slack_config.FIELDS}
    monkeypatch.setattr(os, "environ", env.copy())
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    webhook = "https://hooks.slack.com/services/TLOCAL/BTEST/" + secrets.token_urlsafe()
    signing = secrets.token_hex(16)
    private = iter([webhook, signing])
    public = iter(["CLOCAL", "UONE, UTWO"])
    monkeypatch.setattr(slack_config, "getpass", lambda _: next(private))
    monkeypatch.setattr("builtins.input", lambda _: next(public))
    monkeypatch.setattr(sys, "argv", ["locus", "slack", "--setup"])
    cli.main()
    assert path.exists()
    with monkeypatch.context() as callback:
        callback.setattr(os, "environ", env.copy())
        callback.setenv("LOCUS_SLACK_CHANNEL", "COVERRIDE")
        slack_config.load(slack_config.CALLBACK)
        assert os.environ["LOCUS_SLACK_CHANNEL"] == "COVERRIDE"
        assert slack_config.WEBHOOK not in os.environ
        assert os.environ["LOCUS_SLACK_REVIEWERS"] == "UONE,UTWO"
        assert review_bus.slack_app()
    monkeypatch.setattr(sys, "argv", ["locus", "slack", "--check"])
    cli.main()
    assert os.environ["LOCUS_SLACK_TEAM"] == "TLOCAL"
    assert os.environ[slack_config.WEBHOOK] == webhook
    monkeypatch.setenv("LOCUS_SLACK_TEAM", "TOTHER")
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
    output = capsys.readouterr()
    assert "valid offline" in output.out and "do not match" in output.err
    for value in (webhook, signing):
        assert value not in output.out + output.err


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
