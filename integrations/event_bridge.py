"""Translate finite telemetry batches, never commands or tool settings."""

import asyncio
import base64
import json
from datetime import UTC, datetime
from hashlib import sha256

from fastapi import FastAPI, HTTPException, Request

from ui import app as desk
from ui.intake import MAX_BYTES, Intake, Source, validate_files

from .access import Access


def _otel(envelope):
    for resource in envelope["resourceLogs"]:
        service = next(
            (
                a["value"]["stringValue"]
                for a in resource.get("resource", {}).get("attributes", [])
                if a["key"] == "service.name"
            ),
            "unknown",
        )
        for scope in resource["scopeLogs"]:
            for log in scope["logRecords"]:
                row = {
                    "component": service,
                    "level": log.get("severityText", ""),
                    "message": log["body"]["stringValue"],
                    "attributes": log.get("attributes", []),
                }
                if log.get("traceId"):
                    row["trace_id"] = log["traceId"]
                ts = log.get("timeUnixNano") or log.get("observedTimeUnixNano")
                if ts and int(ts) > 0:
                    row["timestamp"] = datetime.fromtimestamp(
                        int(ts) / 1e9, UTC
                    ).isoformat()
                if int(log.get("severityNumber", 0)) >= 17:
                    row["status"] = "error"
                yield {"logs": [row]}


def _events(kind, data):
    if kind == "ndjson":
        for line in data.splitlines():
            if line.strip():
                yield json.loads(line)
        return
    body = json.loads(data)
    if kind == "otel":
        yield from _otel(body)
    elif kind == "pubsub":
        yield from _events(
            "ndjson", base64.b64decode(body["message"]["data"], validate=True)
        )
    elif kind == "alertmanager":
        if body.get("truncatedAlerts"):
            raise ValueError("Partial alerts")
        for alert in body["alerts"]:
            labels = alert["labels"]
            yield {
                "alert": {
                    "component": labels.get("service")
                    or labels.get("job")
                    or labels.get("instance")
                    or "unknown",
                    "category": labels["alertname"],
                    "message": alert.get("annotations", {}).get("description", ""),
                    "status": alert["status"],
                    "timestamp": alert["endsAt"]
                    if alert["status"] == "resolved"
                    else alert["startsAt"],
                    "labels": labels,
                }
            }
    elif kind == "pagerduty":
        event = body["event"]
        incident = event["data"]
        if event["event_type"] not in {
            "incident.triggered",
            "incident.resolved",
            "incident.acknowledged",
        }:
            raise ValueError("Unsupported event")
        yield {
            "alert": {
                "component": incident["service"]["summary"],
                "timestamp": event["occurred_at"],
                "status": "resolved"
                if event["event_type"] == "incident.resolved"
                else "firing",
                "message": incident["title"],
            }
        }
    elif kind in {"fluent-bit", "vector", "openlineage"}:
        for row in body if isinstance(body, list) else [body]:
            if not isinstance(row, dict) or not row:
                raise ValueError("Expected a JSON record")
            yield {"logs": [row]}
    else:
        raise ValueError("Unknown event type")


def window(kind, data):
    lines = []
    size = 0
    for row in _events(kind, data):
        if not isinstance(row, dict) or not row:
            raise ValueError("Invalid record")
        line = json.dumps(row, allow_nan=False, ensure_ascii=False)
        size += len(line.encode()) + 1
        if size > MAX_BYTES or len(lines) >= 2000:
            raise HTTPException(413, "Window too large")
        lines.append(line)
    if not lines:
        raise ValueError("Empty window")
    raw = "\n".join(lines)
    # Short letter groups avoid resembling credentials or phone numbers.
    digest = sha256((kind + "\n" + raw).encode()).hexdigest()[:32]
    letters = digest.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))
    name = "event." + ".".join(letters[i : i + 8] for i in range(0, len(letters), 8))
    files = [Source(name="window.ndjson", content=raw)]
    validate_files(files)
    return Intake(incident_id=name, files=files)


async def bounded_body(request, limit=MAX_BYTES):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413)
        data.extend(chunk)
    return bytes(data)


def http_app():
    app = FastAPI(openapi_url=None)
    busy = asyncio.Lock()

    @app.post("/events/{kind}")
    async def receive(kind: str, request: Request):
        if request.headers.get(
            "content-encoding", "identity"
        ) != "identity" or request.headers.get("content-type", "").partition(";")[
            0
        ] not in {"application/json", "application/x-ndjson"}:
            raise HTTPException(415)
        data = await bounded_body(request)
        try:
            body = await asyncio.to_thread(window, kind, data)
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            OverflowError,
            RecursionError,
            OSError,
        ):
            raise HTTPException(400, "Invalid event window") from None
        name = body.incident_id
        desk.check_id(name)
        if (desk.OUT / name / "report.json").is_file():
            return {"incident": name, "duplicate": True}
        if busy.locked():
            raise HTTPException(429, "Busy; retry later", headers={"Retry-After": "30"})
        async with busy:
            async for line in desk.staged_events(body, None, []):
                result = json.loads(line)
                if "report" in result:
                    return {"incident": name}
            raise HTTPException(503, "Investigation not published")

    return Access(app, "events")
