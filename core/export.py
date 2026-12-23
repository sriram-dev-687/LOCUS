"""One portable JSON document for the report, investigation steps and model replies."""

import json
from hashlib import sha256
from pathlib import Path

from .models import Package


def responses_digest(replies: dict) -> str:
    return sha256(json.dumps(replies, indent=2).encode()).hexdigest()


def report_json(package: dict, trace: dict, responses: dict | None) -> str:
    return json.dumps(
        {"package": package, "trace": trace, "responses": responses},
        ensure_ascii=False,
        indent=2,
        allow_nan=False,
    )


def _read(path: Path) -> dict:
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("Unavailable report artifact")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise TypeError("Invalid report artifact")
    return data


def read_responses(folder: Path, trace: dict) -> dict:
    replies = _read(folder / "responses.json")
    if "responses_digest" in trace and trace["responses_digest"] != responses_digest(
        replies
    ):
        raise ValueError("Model responses do not match this trace")
    return replies


def export_report(folder: Path) -> str:
    """Support earlier investigations without an offline report.json as well."""
    package = _read(folder / "package.json")
    if Package.model_validate(package).incident_id != folder.name:
        raise ValueError("Mismatched incident")
    trace = _read(folder / "trace.json")
    body = json.dumps(package, ensure_ascii=False, indent=2)
    if (
        trace.get("snapshot") != package
        or not isinstance(trace.get("steps"), list)
        or trace.get("digest") != sha256(body.encode()).hexdigest()
    ):
        raise ValueError("Trace does not match this package")
    return report_json(package, trace, read_responses(folder, trace))
