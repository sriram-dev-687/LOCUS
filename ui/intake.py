"""Bounded dashboard uploads. Only stage names and a report link leave the worker."""

import asyncio
import base64
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import HTTPException, Request
from filelock import Timeout
from pydantic import Field

from connectors.transport import stage as stage_files
from connectors.transport import unpack_zip, valid_path
from core.graph import run
from core.models import Bundle, Model

MAX_BYTES = 10 * 1024 * 1024
MAX_WIRE = 22 * 1024 * 1024


class Source(Model):
    name: str = Field(min_length=1, max_length=200)
    content: str


class Intake(Model):
    incident_id: str = Field(min_length=1, max_length=96)
    files: list[Source] | None = Field(default=None, min_length=1, max_length=64)
    parent_id: str | None = Field(default=None, min_length=1, max_length=96)
    parent_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


def validate_files(files):
    names = set()
    size = 0
    found = False
    for source in files:
        name = source.name
        key = name.lower()
        if not valid_path(name) or key in names:
            raise HTTPException(400, "Unsupported, sensitive or duplicate filename.")
        names.add(key)
        size += len(source.content.encode("utf8"))
        if size > MAX_BYTES:
            raise HTTPException(413, "Select up to 10 MB of files.")
        if "\x00" in source.content:
            raise HTTPException(400, "Use UTF-8 text files.")
        try:
            if key.endswith(".json"):
                data = json.loads(source.content.lstrip("\ufeff"))
                found |= bool(data)
                if key == "alert.json":
                    Bundle(alerts=data if isinstance(data, list) else [data])
            elif key.endswith((".jsonl", ".ndjson")):
                found |= bool(source.content.strip())
                for line in source.content.splitlines():
                    if line.strip():
                        json.loads(line)
            else:
                found |= bool(source.content.strip())
        except (ValueError, RecursionError):
            raise HTTPException(
                400, f"Check the JSON in {name}. Alerts must be nonempty objects."
            ) from None
    if not found:
        raise HTTPException(400, "Include at least one nonempty record.")


async def read_intake(request: Request):
    if (
        request.headers.get("content-type", "").split(";")[0].lower()
        != "application/json"
    ):
        raise HTTPException(415, "Expected JSON.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_WIRE:
            raise HTTPException(413, "The encoded request is too large.")
        data.extend(chunk)
    try:
        body = Intake.model_validate_json(data)
    except ValueError:
        raise HTTPException(
            400, "Check the incident ID and select up to 64 files."
        ) from None
    if (
        body.files
        and len(body.files) == 1
        and body.files[0].name.lower().endswith(".zip")
    ):
        try:
            raw = base64.b64decode(body.files[0].content, validate=True)
            files = await asyncio.to_thread(unpack_zip, raw)
            body = body.model_copy(
                update={"files": [Source(name=k, content=v) for k, v in files.items()]}
            )
        except ValueError:
            raise HTTPException(
                400, "Choose a ZIP of up to 64 UTF-8 evidence files, 10 MB expanded."
            ) from None
    if body.files:
        await asyncio.to_thread(validate_files, body.files)
    return body


async def read_events(request: Request, name: str) -> Intake:
    """One bounded NDJSON window per investigation; never a live control channel."""
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/x-ndjson"
    ):
        raise HTTPException(415, "Expected application/x-ndjson.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "Send a smaller event window.")
        data.extend(chunk)
    try:
        text = data.decode("utf-8-sig")
        count = 0
        for line in text.splitlines():
            if not line.strip():
                continue
            count += 1
            if count > 2000:
                raise HTTPException(413, "Send at most 2000 events per window.")
            row = json.loads(line)
            if not isinstance(row, dict) or not row:
                raise ValueError()
        if not count or "\x00" in text:
            raise ValueError()
    except (ValueError, RecursionError):
        raise HTTPException(
            400, "Expected one nonempty JSON object per line."
        ) from None
    return Intake(incident_id=name, files=[Source(name="window.ndjson", content=text)])


async def events(body: Intake, mounted: Path | None, output: Path):
    """Use a private queue per response. Keep raw input out of report storage."""
    loop = asyncio.get_running_loop()
    queue = asyncio.Queue()

    def emit(**event):
        loop.call_soon_threadsafe(queue.put_nowait, event)

    def stage(name):
        emit(stage=name)

    def investigate():
        try:
            if mounted is not None:
                result = run(mounted, output, on_stage=stage)
            else:
                with TemporaryDirectory(dir=os.getenv("LOCUS_UPLOAD_TMP")) as temp:
                    folder = Path(temp) / body.incident_id
                    stage_files(folder, {f.name: f.content for f in body.files})
                    result = run(folder, output, on_stage=stage, create_only=True)
            emit(report="/reports/" + result.incident_id)
        except FileExistsError:
            emit(error="This ID is in use. Choose a new incident ID.")
        except (ValueError, Timeout, PermissionError):
            emit(
                error="Check the bundle, model settings and existing review before retrying."
            )
        except Exception:  # noqa: BLE001 - terminate the stream without disclosing raw input
            emit(error="Investigation failed. Check the input files and local service.")

    worker = asyncio.create_task(asyncio.to_thread(investigate))
    try:
        while True:
            event = await queue.get()
            yield json.dumps(event) + "\n"
            if "stage" not in event:
                break
    finally:
        await worker
