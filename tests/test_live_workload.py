import json
import subprocess
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def invoke(*args):
    return subprocess.run(
        [sys.executable, "-B", "-m", "tools.live_workload", *args],
        check=False,
        cwd=ROOT,
        text=True,
        capture_output=True,
    )


def test_live_capture_and_read_only_reference(tmp_path):
    bundle = tmp_path / "inventory"
    lock = ROOT / "uv.lock"
    original = lock.read_bytes()
    before = datetime.now(UTC)
    result = invoke("--out", bundle, "--window")
    after = datetime.now(UTC)
    assert result.returncode == 0, result.stderr

    def snapshot():
        return {
            p.relative_to(tmp_path).as_posix(): p.read_bytes()
            for p in tmp_path.rglob("*")
            if p.is_file()
        }

    files = snapshot()
    assert set(files) == {
        "inventory/alert.json",
        "inventory/run_history.json",
        "inventory/logs/queries.jsonl",
        "inventory.ndjson",
    }
    alert = json.loads(files["inventory/alert.json"])
    runs = json.loads(files["inventory/run_history.json"])
    logs = [
        json.loads(row) for row in files["inventory/logs/queries.jsonl"].splitlines()
    ]
    assert [json.loads(row) for row in files["inventory.ndjson"].splitlines()] == [
        {"alert": alert},
        {"runs": runs},
        {"logs": logs},
    ]
    assert len(files["inventory.ndjson"]) <= 10 * 1024 * 1024
    assert set(alert) == {
        "component",
        "timestamp",
        "status",
        "source",
        "source_sha256",
        "jobs",
        "failed_jobs",
    }
    assert alert["source"] == lock.name and alert["status"] == "firing"
    alert_time = datetime.fromisoformat(alert["timestamp"])
    packages = [
        p for p in tomllib.loads(original.decode())["package"] if p.get("wheels")
    ]
    assert len({run["run_id"] for run in runs}) == len(packages) == alert["jobs"]
    assert 0 < alert["failed_jobs"] == sum(run["status"] == "failed" for run in runs)
    common = {"component", "timestamp", "run_id", "package", "version"}
    for package, run, log in zip(packages, runs, logs, strict=True):
        assert set(run) == common | {"status", "data_profile"}
        assert set(log) == common | {"sql", "duration_ns", "input_fields"}
        assert run["component"] == log["component"] == alert["component"]
        assert run["run_id"] == log["run_id"]
        assert run["package"] == log["package"] == package["name"]
        assert run["version"] == log["version"] == package["version"]
        started = datetime.fromisoformat(log["timestamp"])
        assert (
            before
            <= started
            <= datetime.fromisoformat(run["timestamp"])
            <= alert_time
            <= after
        )
        assert log["duration_ns"] >= 0
        assert log["sql"] == logs[0]["sql"]
        wheels = package["wheels"]
        assert log["input_fields"] == sorted({k for wheel in wheels for k in wheel})
        sizes = [w["size"] for w in wheels if "size" in w]
        assert run["data_profile"] == {
            "wheels": len(wheels),
            "sized": len(sizes),
            "bytes": sum(sizes) if sizes else None,
        }
        assert run["status"] == ("success" if len(sizes) == len(wheels) else "failed")

    check = invoke("--verify", bundle)
    assert check.returncode == 0, check.stderr
    assert invoke("--out", bundle).returncode != 0
    assert snapshot() == files
    assert lock.read_bytes() == original
