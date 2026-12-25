"""Estimate wheel mirror storage from the local lock, without downloading artifacts."""

import argparse
import hashlib
import json
import re
import sqlite3
import tomllib
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter_ns
from uuid import uuid4

LOCK = Path(__file__).resolve().parents[1] / "uv.lock"
COMPONENT = "wheel_inventory"
QUERY = """SELECT COUNT(*) AS wheels, COUNT(size) AS sized, SUM(size) AS bytes
FROM (SELECT json_extract(value, '$.size') AS size FROM json_each(?))"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def measure(source: bytes) -> tuple[list[dict], list[dict]]:
    """One storage estimate per package with wheels, in lock order."""
    runs, logs = [], []
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        for package in tomllib.loads(source.decode())["package"]:
            wheels = package.get("wheels")
            if not wheels:
                continue
            job = {
                "component": COMPONENT,
                "run_id": uuid4().hex,
                "package": package["name"],
                "version": package["version"],
            }
            # Pass the entire wheel array to SQLite, including TOML upload times.
            payload = json.dumps(wheels, default=datetime.isoformat)
            started_at = now()
            start = perf_counter_ns()
            profile = dict(db.execute(QUERY, (payload,)).fetchone())
            elapsed = perf_counter_ns() - start
            logs.append(
                {
                    **job,
                    "timestamp": started_at,
                    "sql": QUERY,
                    "duration_ns": elapsed,
                    "input_fields": sorted(set().union(*wheels)),
                }
            )
            # A partial sum cannot be used as the package's storage requirement.
            complete = profile["sized"] == profile["wheels"]
            runs.append(
                {
                    **job,
                    "timestamp": now(),
                    "status": "success" if complete else "failed",
                    "data_profile": profile,
                }
            )
    return runs, logs


def write_jsonl(path: Path, records) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        for record in records:
            print(json.dumps(record), file=stream)


def capture(out: Path, window: bool) -> None:
    if (
        not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", out.name)
        or out.name.strip(".") != out.name
    ):
        raise ValueError("Choose a valid incident directory name (see docs/BUNDLE.md)")
    sibling = out.with_name(out.name + ".ndjson")
    if out.exists() or (window and sibling.exists()):
        raise FileExistsError(
            "Choose a fresh destination; existing captures are never reused"
        )

    source = LOCK.read_bytes()
    runs, logs = measure(source)
    failures = sum(run["status"] == "failed" for run in runs)
    if not failures:
        raise ValueError("No failed jobs observed; no incident written")
    alert = {
        "timestamp": now(),
        "component": COMPONENT,
        "status": "firing",
        "source": LOCK.name,
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "jobs": len(runs),
        "failed_jobs": failures,
    }
    out.mkdir()
    (out / "logs").mkdir()
    write_jsonl(out / "alert.json", [alert])
    write_jsonl(out / "run_history.json", [runs])
    write_jsonl(out / "logs" / "queries.jsonl", logs)
    if window:
        write_jsonl(sibling, [{"alert": alert}, {"runs": runs}, {"logs": logs}])
        print(f"Window: {sibling.resolve()}")
    print(f"Evidence: {out.resolve()} ({failures}/{len(runs)} jobs failed)")


def verify(bundle: Path) -> None:
    """Recount directly from the original TOML, without SQL or writing evidence."""
    source = LOCK.read_bytes()
    alert = json.loads((bundle / "alert.json").read_text(encoding="utf-8"))
    if alert["source_sha256"] != hashlib.sha256(source).hexdigest():
        raise ValueError("The current lock does not match the capture")
    runs = json.loads((bundle / "run_history.json").read_text(encoding="utf-8"))
    packages = (p for p in tomllib.loads(source.decode())["package"] if p.get("wheels"))
    failures = 0
    for package, run in zip(packages, runs, strict=True):
        wheels = package["wheels"]
        sizes = [wheel["size"] for wheel in wheels if "size" in wheel]
        profile = {
            "wheels": len(wheels),
            "sized": len(sizes),
            "bytes": sum(sizes) if sizes else None,
        }
        status = "success" if all("size" in wheel for wheel in wheels) else "failed"
        expected = (package["name"], package["version"], profile, status)
        actual = (run["package"], run["version"], run["data_profile"], run["status"])
        if actual != expected:
            raise ValueError(f"Capture differs from the lock for {package['name']}")
        if status == "failed":
            failures += 1
            print(
                f"{package['name']} {package['version']}: {len(sizes)}/{len(wheels)} sizes present"
            )
    if not failures or (alert["jobs"], alert["failed_jobs"]) != (len(runs), failures):
        raise ValueError("Alert counts do not agree with the lock")
    print(f"Verified {len(runs)} estimates against {LOCK.name}; {failures} incomplete")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--out", type=Path, help="fresh incident directory under an existing parent"
    )
    mode.add_argument(
        "--verify", type=Path, help="read-only check of a capture against uv.lock"
    )
    parser.add_argument(
        "--window", action="store_true", help="also write <out>.ndjson alongside it"
    )
    args = parser.parse_args()
    if args.verify and args.window:
        parser.error("--window requires --out")
    try:
        if args.verify:
            verify(args.verify)
        else:
            capture(args.out, args.window)
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
