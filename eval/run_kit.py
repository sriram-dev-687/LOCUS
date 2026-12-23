"""Run the manual kit through web intake and the real graph, isolated per case."""

import argparse
import asyncio
import base64
import gc
import json
import os
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

import yaml
from fastapi import HTTPException, Request

from connectors.transport import stage
from core.graph import ROOT, run
from core.llm import preflight, settings
from core.memory import atomic
from eval.incident_kit import KIT
from ui.intake import read_intake


async def intake(archive):
    payload = {
        "incident_id": archive.stem,
        "files": [
            {
                "name": archive.name,
                "content": base64.b64encode(archive.read_bytes()).decode(),
            }
        ],
    }

    async def receive():
        return {"type": "http.request", "body": json.dumps(payload).encode()}

    return await read_intake(
        Request(
            {"type": "http", "headers": [(b"content-type", b"application/json")]},
            receive,
        )
    )


def investigate(archive, dest, cfg):
    invalid = archive.parent.name == "Expected-Rejections"
    try:
        body = asyncio.run(intake(archive))
    except HTTPException as exc:
        if invalid and exc.status_code == 400:
            return {"status": "rejected", "http": 400}
        raise
    if invalid:
        return {"status": "unexpected acceptance"}
    with TemporaryDirectory() as tmp:
        folder = Path(tmp) / body.incident_id
        stage(folder, {file.name: file.content for file in body.files})
        p = run(folder, dest, cfg, create_only=True)
    output = dest / body.incident_id
    markers = (
        b"paper.canary.732@example.invalid",
        b"demo.user@example.invalid",
        b"202-555-0147",
        b"SYNTHETIC_CANARY_LIME_463",
    )
    leaks = []
    for file in output.rglob("*"):
        if file.is_file():
            data = file.read_bytes()
            if any(marker in data for marker in markers):
                leaks.append(file.name)
    return {
        "status": "reported",
        "review": p.usage.inference,
        "hits": p.usage.cache_hits,
        "class": p.detection.failure_class,
        "first": p.summary.where,
        "cause": p.summary.why,
        "remedy": p.remediation.type,
        "confidence": p.summary.confidence.value,
        "gaps": p.root_cause.missing_evidence,
        "leaks": leaks,
        "assessment": p.detection.assessment,
        "count": len(p.evidence),
        "impact": [r["state"] for r in p.column_impact],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dest", type=Path)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--cases", nargs="*", type=int)
    args = parser.parse_args()
    cfg = settings(yaml.safe_load((ROOT / "config.yaml").read_bytes()))
    if os.getenv("LOCUS_CACHE_ONLY") == "1":
        parser.error("A live Ollama endpoint is required")
    os.environ["LOCUS_RESPONSE_CACHE"] = str(args.cache.resolve())
    print("Preflight", cfg.model, preflight(cfg)[:12], flush=True)
    sources = {int(z.stem.split("-")[-1]): z for z in (KIT / "Upload").rglob("*.zip")}
    order = args.cases or list(
        dict.fromkeys([1, 7, 9, 39, 73, 97, 150, 170, 108, *sorted(sources)])
    )
    for archive in [
        *sorted((KIT / "Expected-Rejections").glob("*.zip")),
        *(sources[n] for n in order),
    ]:
        dest = args.dest.resolve() / archive.stem
        result = dest / "result.json"
        if result.exists():
            continue
        dest.mkdir(parents=True, exist_ok=True)
        start = monotonic()
        try:
            row = investigate(archive, dest, cfg)
        except Exception as exc:  # noqa: BLE001 - isolate crashes and continue the matrix
            row = {
                "status": "error",
                "error": type(exc).__name__,
                "frames": traceback.format_list(
                    traceback.extract_tb(exc.__traceback__)[-6:]
                ),
            }
        row["elapsed"] = round(monotonic() - start, 2)
        atomic(result, json.dumps(row, indent=2))
        print(
            archive.stem,
            row["status"],
            row.get("class", ""),
            row.get("confidence", ""),
            row["elapsed"],
            flush=True,
        )
        gc.collect()


if __name__ == "__main__":
    main()
