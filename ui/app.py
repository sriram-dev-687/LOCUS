"""Loopback dashboard with a separate, single-write human decision record."""

import json
import os
import re
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path, PureWindowsPath
from typing import Literal

import yaml
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from filelock import FileLock, Timeout

from core.export import export_report
from core.graph import ROOT, run
from core.llm import settings
from core.memory import atomic
from core.models import Model, Package
from core.playbooks import load as load_playbooks
from core.security import mask

from .intake import events, read_events, read_intake
from .report import TEMPLATES, decision_label, framework_page, render

app = FastAPI(title="LOCUS")
app.mount("/static", StaticFiles(directory=ROOT / "ui/static"), name="static")
INPUT = ROOT / os.getenv("INCIDENT_ROOT", "incidents")
OUT = ROOT / "out"


class Incident(Model):
    incident_id: str


class DecisionInput(Model):
    choice: Literal["approve", "reject", "request_more_investigation"]
    revision: str


def check_id(name):
    if (
        not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,95}", name)
        or name.endswith(".")
        or PureWindowsPath(name).is_reserved()
        or mask(name)[1]
    ):
        raise HTTPException(400, "Invalid incident ID")


def folder(root, name):
    """Allow direct children of the configured root only."""
    check_id(name)
    path = root.resolve() / name
    if path.resolve() != path or not path.is_dir():
        raise HTTPException(404, "Unknown incident")
    return path


def package_file(name: str) -> Path:
    """Return an existing report package file without turning missing files into 500s."""
    file = folder(OUT, name) / "package.json"
    if file.is_symlink() or not file.is_file():
        raise HTTPException(404, "Unknown incident")
    return file


def load_package(file: Path) -> Package:
    """Validate a stored package or surface missing or corrupt data as 404."""
    try:
        package = Package.model_validate_json(file.read_bytes())
        if package.incident_id != file.parent.name:
            raise ValueError("Mismatched package directory")
        return package
    except (OSError, ValueError):
        raise HTTPException(404, "Unknown incident") from None


def load_settings():
    return settings(yaml.safe_load((ROOT / "config.yaml").read_text()))


def local(request):
    """Reject cross-site writes."""
    if request.headers.get("origin") not in (None, str(request.base_url).rstrip("/")):
        raise HTTPException(403)


@app.get("/", response_class=HTMLResponse)
def home():
    """List packages and available local incidents."""
    rows = []
    skipped = 0
    for file in OUT.glob("*/package.json"):
        try:
            folder(OUT, file.parent.name)
            if file.is_symlink() or mask(file.parent.name)[1]:
                continue
            package = load_package(file)
            rows.append(
                {
                    "package": package,
                    "time": file.stat().st_mtime,
                    "decision": decision_label(file.with_name("decision.json")),
                }
            )
        except (OSError, ValueError, HTTPException):
            skipped += 1
    rows.sort(key=lambda row: row["time"], reverse=True)
    inputs = []
    for path in sorted(INPUT.glob("*")):
        try:
            folder(INPUT, path.name)
        except HTTPException:
            continue
        if not mask(path.name)[1] and not (OUT / path.name / "decision.json").exists():
            inputs.append(path.name)
    try:
        mode = load_settings().model
    except (OSError, ValueError, TypeError, yaml.YAMLError):
        mode = "unconfigured"
    # A broken local playbook must not block access to existing reports.
    try:
        books = load_playbooks(ROOT / "playbooks")
    except (OSError, ValueError):
        books = {}
    examples = [
        books[key] for key in ("contract", "pipeline", "quality", "sql") if key in books
    ]
    return TEMPLATES.get_template("home.html").render(
        rows=rows, inputs=inputs, mode=mode, skipped=skipped, examples=examples
    )


@app.get("/model/status")
def model_status():
    from core.llm import available

    try:
        cfg = load_settings()
        return {"model": cfg.model, "ready": available(cfg)}
    except (OSError, ValueError, TypeError, yaml.YAMLError):
        return {"model": "Ollama", "ready": False}


@app.get("/framework", response_class=HTMLResponse)
def framework():
    """Serve the technical report and its chapter navigation."""
    return framework_page(ROOT / "docs/FRAMEWORK.md")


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
    file = package_file(name)
    return render(file, live=True, package=load_package(file))


@app.post("/incidents/stream")
async def investigate(request: Request):
    """Run a mounted bundle or a temporary upload with live stage updates."""
    local(request)
    body = await read_intake(request)
    return start_investigation(body)


@app.post("/events/{name}")
async def ingest_events(name: str, request: Request):
    """Receive a finite window from a local log forwarder and stream stage updates."""
    local(request)
    check_id(name)
    return start_investigation(await read_events(request, name))


def start_investigation(body):
    check_id(body.incident_id)
    mounted = None
    if body.files is None:
        mounted = folder(INPUT, body.incident_id)
    elif (INPUT / body.incident_id).exists() or (OUT / body.incident_id).exists():
        raise HTTPException(409, "This ID is in use. Choose a new incident ID.")
    return StreamingResponse(
        events(body, mounted, OUT),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@app.get("/reports/{name}/package.json")
def package(name: str):
    """Download the masked evidence package."""
    return FileResponse(package_file(name), filename="package.json")


@app.get("/reports/{name}/report.json")
def download_report(name: str):
    """Download one complete run, including investigations saved before this route."""
    path = folder(OUT, name)
    lock = OUT / ("." + sha256(name.encode()).hexdigest() + ".lock")
    try:
        with FileLock(str(lock), timeout=0):
            body = export_report(path)
    except Timeout:
        raise HTTPException(
            409, "Investigation in progress. Retry after it finishes."
        ) from None
    except (OSError, TypeError, ValueError):
        raise HTTPException(
            404, "Complete report unavailable or inconsistent."
        ) from None
    return Response(
        body,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="LOCUS-{name}.json"',
            "Cache-Control": "no-store",
        },
    )


@app.get("/reports/{name}/evidence/{item_id}")
def evidence(name: str, item_id: str):
    """Resolve a locator to the immutable masked record, never a raw file."""
    p = load_package(package_file(name))
    for entry in p.evidence:
        if entry.id == item_id:
            return entry
    raise HTTPException(404, "Unknown evidence")


@app.post("/reports/{name}/decision")
def decide(name: str, body: DecisionInput, request: Request):
    """Record approve/reject once, or run a deeper read-only pass when requested."""
    local(request)
    file = package_file(name)
    path = file.parent
    with FileLock(str(OUT / ("." + sha256(name.encode()).hexdigest() + ".lock"))):
        p = load_package(file)
        revision = sha256(p.model_dump_json().encode()).hexdigest()
        if body.revision != revision or (path / "decision.json").exists():
            raise HTTPException(409, "Stale or already decided")
        if body.choice != "request_more_investigation":
            result = {
                "choice": body.choice,
                "revision": revision,
                "at": datetime.now(UTC).isoformat(),
            }
            atomic(path / "decision.json", json.dumps(result, indent=2))
            return result
        try:
            source = folder(INPUT, name)
        except HTTPException:
            source = None
        if source is None:
            result = {
                "choice": body.choice,
                "revision": revision,
                "at": datetime.now(UTC).isoformat(),
            }
            atomic(path / "decision.json", json.dumps(result, indent=2))
            return {**result, "investigated": False}
    try:
        updated = run(source, OUT, deeper=True)
    except (ValueError, Timeout, PermissionError):
        raise HTTPException(409, "Bundle unavailable or already decided") from None
    new_revision = sha256(updated.model_dump_json().encode()).hexdigest()
    return {
        "choice": body.choice,
        "investigated": True,
        "revision": new_revision,
        "report": "/reports/" + updated.incident_id,
        "at": datetime.now(UTC).isoformat(),
    }
