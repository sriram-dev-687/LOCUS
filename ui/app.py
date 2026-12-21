"""Loopback dashboard with a separate, single-write human decision record."""

import html
import json
import os
import re
from datetime import UTC, datetime
from hashlib import sha256
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from filelock import FileLock, Timeout

from core.graph import ROOT, run
from core.memory import atomic
from core.models import Model, Package
from core.security import mask

from .report import render

app = FastAPI(title="LOCUS")
INPUT = ROOT / os.getenv("INCIDENT_ROOT", "incidents")
OUT = ROOT / "out"


class Incident(Model):
    incident_id: str


class DecisionInput(Model):
    choice: Literal["approve", "reject", "request_more_investigation"]
    revision: str


def folder(root, name):
    """Allow direct children of the configured root only."""
    if not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,95}", name) or name.endswith(
        "."
    ):
        raise HTTPException(400, "Invalid incident ID")
    path = root.resolve() / name
    if path.resolve() != path or not path.is_dir():
        raise HTTPException(404, "Unknown incident")
    return path


def local(request):
    """Reject cross-site writes."""
    if request.headers.get("origin") not in (None, str(request.base_url).rstrip("/")):
        raise HTTPException(403)


@app.get("/", response_class=HTMLResponse)
def home():
    """List packages and available local incidents."""
    rows = []
    for file in sorted(OUT.glob("*/package.json")):
        name = html.escape(file.parent.name, quote=True)
        rows.append(f'<li><a href="/reports/{name}">{name}</a></li>')
    inputs = [
        html.escape(p.name)
        for p in sorted(INPUT.glob("*"))
        if p.is_dir() and not mask(p.name)[1]
    ]
    return (
        """<!doctype html><title>LOCUS</title><body style="font:18px system-ui;margin:8% auto;max-width:750px;color:#152b40">
    <strong style="color:#007568">LOCUS</strong><h1>Investigation desk</h1>
    <h2>Reports</h2><ul>"""
        + ("".join(rows) or "No packages yet.")
        + """</ul>
    <h2>Available bundles</h2><select style="padding:10px" id="bundle">"""
        + "".join(f"<option>{i}</option>" for i in inputs)
        + """</select>
    <button style="padding:10px" onclick="start(this)">Investigate</button><p id="note"></p>
    <script>async function start(b){b.disabled=true;note.textContent='Investigating…';const id=bundle.value;let r=await fetch('/incidents',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({incident_id:id})});if(r.ok)location.href='/reports/'+encodeURIComponent(id);else note.textContent='Investigation unavailable. Check the bundle or existing decision.';b.disabled=false}</script>"""
    )


@app.post("/incidents")
def webhook(body: Incident, request: Request):
    """Accept a pre-mounted bundle ID, never paths or arbitrary tool arguments."""
    local(request)
    try:
        p = run(folder(INPUT, body.incident_id), OUT)
    except (ValueError, Timeout, PermissionError):
        raise HTTPException(409, "Bundle unavailable or already decided") from None
    return {"report": "/reports/" + p.incident_id, "status": p.status}


@app.get("/reports/{name}", response_class=HTMLResponse)
def report(name: str):
    """Render the stored package."""
    return render(folder(OUT, name) / "package.json")


@app.get("/reports/{name}/package.json")
def package(name: str):
    """Download the masked evidence package."""
    return FileResponse(folder(OUT, name) / "package.json", filename="package.json")


@app.get("/reports/{name}/evidence/{item_id}")
def evidence(name: str, item_id: str):
    """Resolve a locator to the immutable masked record, never a raw file."""
    p = Package.model_validate_json((folder(OUT, name) / "package.json").read_bytes())
    for entry in p.evidence:
        if entry.id == item_id:
            return entry
    raise HTTPException(404, "Unknown evidence")


@app.post("/reports/{name}/decision")
def decide(name: str, body: DecisionInput, request: Request):
    """Record once against the reviewed revision. No action is executed."""
    local(request)
    path = folder(OUT, name)
    with FileLock(str(OUT / ("." + sha256(name.encode()).hexdigest() + ".lock"))):
        p = Package.model_validate_json((path / "package.json").read_bytes())
        revision = sha256(p.model_dump_json().encode()).hexdigest()
        if body.revision != revision or (path / "decision.json").exists():
            raise HTTPException(409, "Stale or already decided")
        result = {
            "choice": body.choice,
            "revision": revision,
            "at": datetime.now(UTC).isoformat(),
        }
        atomic(path / "decision.json", json.dumps(result, indent=2))
        return result
