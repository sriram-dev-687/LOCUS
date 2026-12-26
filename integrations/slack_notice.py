"""Outgoing completion notices only. No review endpoint, callbacks or raw evidence."""

import json
import logging
import os
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlsplit

from . import slack_config

logger = logging.getLogger("uvicorn.error")


def message(name, severity):
    title = "LOCUS investigation complete"
    text = f"{title}\nIncident: {name}\nSeverity: {severity}\nNo changes applied."
    return {
        "text": title,
        "blocks": [{"type": "section", "text": {"type": "plain_text", "text": text}}],
        "unfurl_links": False,
        "unfurl_media": False,
    }


def send(body):
    # Only contact Slack. Keep the webhook path out of HTTP client logs.
    url = os.getenv(slack_config.WEBHOOK, "")
    slack_config.workspace(url)
    parsed = urlsplit(url)
    client = HTTPSConnection(parsed.hostname, timeout=5)
    try:
        client.request(
            "POST", parsed.path, json.dumps(body), {"Content-Type": "application/json"}
        )
        response = client.getresponse()
        if response.status != 200 or response.read(64).strip() != b"ok":
            raise ValueError("Slack did not accept the notification.")
    except (HTTPException, OSError):
        raise ValueError("Slack notification delivery failed.") from None
    finally:
        client.close()


def deliver(name, severity):
    try:
        send(message(name, severity))
    except ValueError:
        logger.warning("Slack notification failed. Report saved; no automatic retry.")
    else:
        logger.info("Slack accepted the investigation notification.")


def schedule(tasks, package):
    if tasks is not None and os.getenv(slack_config.AUTO) == "1":
        tasks.add_task(deliver, package.incident_id, package.detection.severity)
