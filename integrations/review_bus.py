"""Human review notifications and read-only, revision-specific agent handoff."""

import asyncio
import hmac
import json
import os
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from connectors.remote import endpoint
from core.export import export_report
from ui import app as desk
from ui.revisions import DecisionInput, locked, read_review

from . import slack_notice
from .access import Access
from .event_bridge import bounded_body


def card(name, channel, interactive=False):
    sheet = desk.approval(name)
    if sheet["decision"]:
        raise ValueError("This revision was already reviewed")
    if channel == "slack" and not interactive:
        return slack_notice.message(name, sheet["severity"])
    link = endpoint(os.environ["LOCUS_REVIEW_URL"]) + f"/reports/{name}#proposal"
    text = f"{sheet['severity']} / {name} / {sheet['readiness']} / revision {sheet['revision'][:12]}. No change applied."
    if channel == "teams":
        return {
            "type": "message",
            "attachments": [
                {
                    "contentType": "application/vnd.microsoft.card.adaptive",
                    "content": {
                        "type": "AdaptiveCard",
                        "version": "1.4",
                        "body": [{"type": "TextBlock", "text": text, "wrap": True}],
                        "actions": [
                            {
                                "type": "Action.OpenUrl",
                                "title": "Review in LOCUS",
                                "url": link,
                            }
                        ],
                    },
                }
            ],
        }
    actions = [
        {
            "type": "button",
            "text": {"type": "plain_text", "text": "Review in LOCUS"},
            "url": link,
            "action_id": "review",
        }
    ]
    if interactive and sheet["readiness"] == "conditional":
        for choice in ("approve", "reject"):
            actions.append(
                {
                    "type": "button",
                    "text": {
                        "type": "plain_text",
                        "text": choice.title() + " proposal",
                    },
                    "action_id": choice,
                    "value": json.dumps([name, sheet["revision"]]),
                    "confirm": {
                        "title": {"type": "plain_text", "text": "Record decision?"},
                        "text": {
                            "type": "plain_text",
                            "text": "Confirm you reviewed this revision. No change will be applied.",
                        },
                        "confirm": {"type": "plain_text", "text": choice.title()},
                        "deny": {"type": "plain_text", "text": "Cancel"},
                    },
                }
            )
    return {
        "text": "LOCUS review requested",
        "blocks": [
            {"type": "section", "text": {"type": "plain_text", "text": text}},
            {"type": "actions", "elements": actions},
        ],
    }


def notify(name, channel, send, interactive):
    if interactive and channel != "slack":
        raise ValueError("Interactive callbacks require Slack")
    body = card(name, channel, interactive)
    if not send:
        return json.dumps(body, indent=2)
    if channel == "slack" and not interactive:
        slack_notice.send(body)
        return "Slack accepted the notification. No decision recorded."
    url = os.environ[f"LOCUS_{channel.upper()}_WEBHOOK"]
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.fragment
    ):
        raise ValueError("Expected a secure webhook")
    try:
        with httpx.Client(timeout=10, trust_env=False) as client:
            result = client.post(url, json=body)
            result.raise_for_status()
            if channel == "slack" and result.text.strip() != "ok":
                raise ValueError("Slack did not accept the card")
    except (httpx.HTTPError, httpx.InvalidURL):
        raise ValueError("Notification delivery failed") from None
    return "Notification accepted; no decision recorded."


def slack_app():
    secret = os.environ["LOCUS_SLACK_SIGNING_SECRET"].encode()
    team = os.environ["LOCUS_SLACK_TEAM"]
    channel = os.environ["LOCUS_SLACK_CHANNEL"]
    reviewers = set(os.environ["LOCUS_SLACK_REVIEWERS"].split(","))
    if len(secret) < 32 or not team or not channel or "" in reviewers:
        raise ValueError("Incomplete Slack review configuration")
    app = FastAPI(openapi_url=None)

    @app.post("/slack/actions")
    async def actions(request: Request):
        data = await bounded_body(request, 65536)
        ts = request.headers.get("x-slack-request-timestamp", "")
        if (
            not ts.isascii()
            or not ts.isdigit()
            or len(ts) > 12
            or abs(time.time() - int(ts)) > 300
        ):
            raise HTTPException(401)
        signature = (
            b"v0="
            + hmac.digest(secret, b"v0:" + ts.encode() + b":" + data, "sha256")
            .hex()
            .encode()
        )
        if not hmac.compare_digest(
            signature, request.headers.get("x-slack-signature", "").encode()
        ):
            raise HTTPException(401)
        try:
            (payload,) = parse_qs(data.decode(), max_num_fields=2)["payload"]
            event = json.loads(payload)
            (action,) = event["actions"]
            user = event["user"]["id"]
            if (
                event["type"] != "block_actions"
                or event["team"]["id"] != team
                or event["channel"]["id"] != channel
                or user not in reviewers
            ):
                raise HTTPException(403)
            if action["action_id"] == "review":
                return {}
            if action["action_id"] not in {"approve", "reject"}:
                raise HTTPException(400)
            name, revision = json.loads(action["value"])
            body = DecisionInput(
                choice=action["action_id"], revision=revision, reviewer="Slack " + user
            )
            if (
                not isinstance(name, str)
                or (await asyncio.to_thread(desk.approval, name))["readiness"]
                != "conditional"
            ):
                raise HTTPException(409)
        except (KeyError, ValueError, TypeError, RecursionError):
            raise HTTPException(400, "Malformed action") from None
        await asyncio.to_thread(desk.record_decision, name, body)
        return {
            "response_type": "ephemeral",
            "text": "Decision recorded. No change applied.",
        }

    return app


def approved(name, revision):
    file = desk.package_file(name)
    with locked(desk.OUT, name):
        package = desk.load_package(file)
        review, decision = read_review(file.parent, package)
        if not (
            decision
            and decision.choice == "approve"
            and decision.scope == "proposal"
            and review.revision == revision
            and desk.decision_scope(package) == "proposal"
            and not package.remediation.applied
        ):
            raise HTTPException(409, "No approved proposal at this revision")
        export_report(file.parent)
        return {
            "package": package.model_dump(mode="json"),
            "decision": decision.model_dump(mode="json"),
            "applied": False,
        }


def agent_app():
    """A2A 0.3 synchronous message/send. No task execution or decision methods."""
    app = FastAPI(openapi_url=None)
    url = endpoint(os.environ["LOCUS_AGENT_URL"])

    @app.get("/.well-known/agent-card.json")
    def description():
        return {
            "name": "LOCUS",
            "description": "Read a human-reviewed change proposal",
            "url": url + "/a2a",
            "version": "1.0.0",
            "protocolVersion": "0.3.0",
            "preferredTransport": "JSONRPC",
            "capabilities": {"streaming": False},
            "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
            "security": [{"bearer": []}],
            "defaultInputModes": ["application/json"],
            "defaultOutputModes": ["application/json"],
            "skills": [
                {
                    "id": "approved-proposal",
                    "name": "Approved proposal",
                    "description": "Fetch by incident_id and revision",
                    "tags": ["review"],
                }
            ],
        }

    @app.post("/a2a")
    async def retrieve(request: Request):
        rpc = {"jsonrpc": "2.0", "id": None}
        try:
            obj = json.loads(await bounded_body(request, 8192))
            if (
                obj["jsonrpc"] != "2.0"
                or obj["method"] != "message/send"
                or not isinstance(obj["id"], (str, int))
            ):
                raise ValueError
            rpc["id"] = obj["id"]
            msg = obj["params"]["message"]
            (part,) = msg["parts"]
            if msg["role"] != "user" or part["kind"] != "data":
                raise ValueError
            params = part["data"]
            if not isinstance(params["incident_id"], str) or not isinstance(
                params["revision"], str
            ):
                raise TypeError
            result = await asyncio.to_thread(
                approved, params["incident_id"], params["revision"]
            )
            rpc["result"] = {
                "kind": "message",
                "messageId": str(uuid4()),
                "role": "agent",
                "parts": [{"kind": "data", "data": result}],
            }
        except (
            HTTPException,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            RecursionError,
        ):
            rpc["error"] = {
                "code": -32602,
                "message": "Approved revision unavailable or invalid request",
            }
        return JSONResponse(rpc, headers={"Cache-Control": "no-store"})

    return Access(app, "agent")
