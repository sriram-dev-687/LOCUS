"""Loopback dashboard with a separate, single-write human decision record."""

import asyncio
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from shutil import copyfile

import yaml
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from filelock import Timeout

from core.export import export_report
from core.graph import ROOT, run
from core.llm import settings
from core.memory import atomic
from core.models import Model, Package
from core.playbooks import load as load_playbooks
from core.security import mask
from integrations import slack_notice

from .intake import Intake, events, read_events, read_intake
from .report import TEMPLATES, decision_label, framework_page, render
from .revisions import (
    DecisionInput,
    Record,
    Review,
    locked,
    publish_revision,
    read_review,
    revision,
    staging,
)

app = FastAPI(title="LOCUS")
app.mount("/static", StaticFiles(directory=ROOT / "ui/static"), name="static")
INPUT = ROOT / os.getenv("INCIDENT_ROOT", "incidents")
OUT = ROOT / "out"


class Incident(Model):
    incident_id: str


@app.exception_handler(RequestValidationError)
async def invalid_review(request: Request, exc: RequestValidationError):
    """FastAPI's default validation response includes the original input."""
    if request.url.path.endswith("/decision"):
        return JSONResponse({"detail": "Invalid review fields."}, status_code=422)
    return await request_validation_exception_handler(request, exc)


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
    if file.is_symlink() or not file.is_file() or file.stat().st_nlink != 1:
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
    origins = request.headers.getlist("origin")
    if (
        origins
        and origins != [str(request.url.replace(path="", query="", fragment=""))]
    ) or (request.headers.get("sec-fetch-site") not in (None, "none", "same-origin")):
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
            _, decision = read_review(file.parent, package)
            label = decision_label(file.with_name("decision.json"))
            if (
                decision
                and decision.choice == "approve"
                and decision.scope in ("monitoring", "evidence_request")
            ):
                label = "Accepted " + decision.scope.replace("_", " ")
            rows.append(
                {
                    "package": package,
                    "time": file.stat().st_mtime,
                    "decision": label,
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
        if not (OUT / path.name).exists():
            inputs.append(path.name)
    try:
        cfg = load_settings()
        mode = f"{cfg.provider} / {cfg.model}"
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
        return {"model": cfg.model, "provider": cfg.provider, "ready": available(cfg)}
    except (OSError, ValueError, TypeError, yaml.YAMLError):
        return {"model": "Invalid model configuration", "ready": False}


@app.get("/framework", response_class=HTMLResponse)
def framework():
    """Serve the technical report and its chapter navigation."""
    return framework_page(ROOT / "docs/FRAMEWORK.md")


@app.post("/incidents")
def webhook(body: Incident, request: Request, background: BackgroundTasks):
    """Accept a pre-mounted bundle ID, never paths or arbitrary tool arguments."""
    local(request)
    try:
        p = run(folder(INPUT, body.incident_id), OUT, create_only=True)
    except (ValueError, Timeout, OSError):
        raise HTTPException(409, "Bundle unavailable or ID already in use") from None
    slack_notice.schedule(background, p)
    return {"report": "/reports/" + p.incident_id, "status": p.status}


@app.get("/reports/{name}", response_class=HTMLResponse)
def report(name: str):
    """Render the stored package."""
    file = package_file(name)
    with locked(OUT, name):
        p = load_package(file)
        review, decision = read_review(file.parent, p)
        history = [item.row(name) for item in review.history]
        if decision:
            history.append(decision.row(name))
        return HTMLResponse(
            render(file, live=True, package=p, history=history),
            headers={"Cache-Control": "no-store"},
        )


def approval(name: str):
    from core.approval import build_approval

    file = package_file(name)
    with locked(OUT, name):
        p = load_package(file)
        _, decision = read_review(file.parent, p)
        return build_approval(p, decision.model_dump(mode="json") if decision else None)


@app.get("/reports/{name}/approval.json")
def approval_json(name: str):
    """Download a decision brief, not an execution request."""
    return JSONResponse(
        approval(name),
        headers={
            "Content-Disposition": f'attachment; filename="LOCUS-{name}-approval.json"',
            "Cache-Control": "no-store",
        },
    )


@app.get("/reports/{name}/approval.html", response_class=HTMLResponse)
def approval_html(name: str):
    from ui.approval import render_approval

    return HTMLResponse(
        render_approval(approval(name)), headers={"Cache-Control": "no-store"}
    )


@app.post("/incidents/stream")
async def investigate(request: Request):
    """Run a mounted bundle or a temporary upload with live stage updates."""
    local(request)
    body = await read_intake(request)
    return await start_investigation(body)


@app.post("/events/{name}")
async def ingest_events(name: str, request: Request):
    """Receive a finite window from a local log forwarder and stream stage updates."""
    local(request)
    check_id(name)
    return await start_investigation(await read_events(request, name))


def parent_history(body: Intake) -> list[Record]:
    """Only a recorded request on this exact parent revision permits a linked upload."""
    if not body.parent_id and not body.parent_revision:
        return []
    if not body.parent_id or not body.parent_revision or not body.files:
        raise HTTPException(
            400, "Include both parent fields and the complete evidence bundle."
        )
    file = package_file(body.parent_id)
    with locked(OUT, body.parent_id):
        review, decision = read_review(file.parent, load_package(file))
        if (
            not decision
            or decision.choice != "request_more_investigation"
            or decision.revision != body.parent_revision
        ):
            raise HTTPException(
                409, "This revision has no matching investigation request."
            )
        return [*review.history, decision]


async def staged_events(
    body: Intake, mounted: Path | None, history: list[Record], background=None
):
    """Publish a stream result and its provenance together, never a partial upload."""
    name = body.incident_id
    try:
        with staging(OUT, name) as work:
            async for line in events(body, mounted, work):
                if "report" in json.loads(line):
                    path = work / name
                    p = await asyncio.to_thread(load_package, path / "package.json")
                    if not mounted:
                        Review(
                            revision=revision(p),
                            source="upload",
                            history=history,
                            parent_id=body.parent_id,
                            parent_revision=body.parent_revision,
                        ).save(path)
                    with locked(OUT, name):
                        if (OUT / name).exists() or (
                            not mounted and (INPUT / name).exists()
                        ):
                            raise FileExistsError
                        path.rename(OUT / name)
                    slack_notice.schedule(background, p)
                yield line
    except (OSError, ValueError, HTTPException):
        yield (
            json.dumps({"error": "Report not published. Check the ID and retry."})
            + "\n"
        )


async def start_investigation(body: Intake):
    check_id(body.incident_id)
    history = await asyncio.to_thread(parent_history, body)
    mounted = None
    if body.files is None:
        mounted = folder(INPUT, body.incident_id)
        if (OUT / body.incident_id).exists():
            return JSONResponse(
                {"error": "This ID is in use. Review the existing report."},
                status_code=409,
            )
    elif (INPUT / body.incident_id).exists() or (OUT / body.incident_id).exists():
        raise HTTPException(409, "This ID is in use. Choose a new incident ID.")
    background = BackgroundTasks()
    return StreamingResponse(
        staged_events(body, mounted, history, background),
        background=background,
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
    try:
        with locked(OUT, name):
            body = export_report(path)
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


def decision_scope(p: Package):
    from core.approval import build_approval

    readiness = build_approval(p)["readiness"]
    if readiness == "observe" or p.remediation.type == "wait":
        return "monitoring"
    if readiness == "evidence_required" or p.remediation.type == "escalate":
        return "evidence_request"
    return "proposal"


def deeper_pass(source: Path, path: Path, review: Review, record: Record) -> str:
    """Caller holds the live graph lock; run in a private output root until verified."""
    with staging(OUT, path.name) as work:
        staged = work / path.name
        audit = path / "blocked_actions.json"
        if audit.exists():
            if audit.is_symlink() or audit.stat().st_nlink != 1:
                raise ValueError("Unsafe audit log")
            staged.mkdir()
            copyfile(audit, staged / audit.name)
        updated = run(source, work, deeper=True)
        current = revision(load_package(staged / "package.json"))
        history = [*review.history, record]
        if current != revision(updated) or any(
            row.revision == current for row in history
        ):
            raise ValueError("No distinct matching revision")
        Review(
            revision=current,
            source="mounted",
            history=history,
        ).save(staged)
        publish_revision(path, staged, review.revision)
        return current


@app.post("/reports/{name}/decision")
def decide(name: str, body: DecisionInput, request: Request):
    """Record a review only; no decision can execute a remediation."""
    local(request)
    return record_decision(name, body)


def record_decision(name: str, body: DecisionInput):
    """Shared revision gate, called only after transport-specific authorization."""
    file = package_file(name)
    path = file.parent
    more = body.choice == "request_more_investigation"
    with locked(OUT, name):
        p = load_package(file)
        review, decision = read_review(path, p)
        if body.revision != review.revision or decision:
            raise HTTPException(409, "Stale or already decided")
        source = None
        if more and review.source == "mounted" and (INPUT / name).exists():
            source = folder(INPUT, name)
        if more:
            scope = "investigation"
            summary = (
                "Deeper read-only pass requested. Prior diagnosis: " + p.summary.why
                if source
                else "No investigation ran. Original inputs are unavailable; raw uploads are not retained. "
                "Reupload the complete evidence bundle under a new incident ID. Prior diagnosis: "
                + p.summary.why
            )
        else:
            scope = decision_scope(p)
            action = "Accepted" if body.choice == "approve" else "Rejected"
            summary = f"{action} {scope.replace('_', ' ')} only. No change applied."
        record = Record(
            incident_id=name,
            choice=body.choice,
            revision=review.revision,
            reviewer=body.reviewer or "",
            comment=body.comment or "",
            at=datetime.now(UTC),
            summary=summary,
            scope=scope,
        )
        result = {**record.model_dump(mode="json"), "applied": False}
        try:
            if source:
                current = deeper_pass(source, path, review, record)
                return {
                    **result,
                    "status": "awaiting_review",
                    "investigated": True,
                    "reviewed_revision": review.revision,
                    "revision": current,
                    "report": "/reports/" + name,
                }
            atomic(path / "decision.json", record.model_dump_json(indent=2))
        except (OSError, ValueError, Timeout):
            raise HTTPException(
                409, "Review not saved. Check the bundle and retry."
            ) from None
        if more:
            return {
                **result,
                "status": "reupload_required",
                "investigated": False,
                "requires_reupload": True,
                "parent_id": name,
                "parent_revision": review.revision,
            }
        return {**result, "status": "recorded"}
