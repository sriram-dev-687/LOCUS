"""Log ingestion, trace grouping and template pairing."""

import json
import time
from datetime import UTC, datetime

import pytest
import yaml

from connectors.discovery import DiscoveryBundle
from connectors.file_bundle import FileBundle
from core.budget import Settings
from core.correlate import Correlation, event
from core.gateway import Gateway
from core.graph import ROOT, run
from core.logparse import normalize_structured_log, parse_line, parse_log_file


def _write(path, content: str | bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf8")


def test_parse_line_formats_and_no_tz_guessing():
    iso = parse_line("2026-12-01T15:30:01+05:30 ERROR [normalize] schema mismatch")
    assert iso["timestamp"] == "2026-12-01T10:00:01+00:00"
    assert iso["level"] == "error"
    assert iso["component"] == "normalize"

    airflow = parse_line(
        "[2026-12-01, 10:00:01 UTC] {taskinstance.py:1399} ERROR - Task failed component=load_orders run_id=R42"
    )
    assert airflow["timestamp"] == "2026-12-01T10:00:01+00:00"
    assert airflow["level"] == "error"
    assert airflow["component"] == "taskinstance.py"
    assert airflow["run_id"] == "R42"

    naive_dt = parse_line(
        "2026-12-01 10:00:01,234 - pipeline.sync - WARNING - retrying"
    )
    assert naive_dt["timestamp"] is None
    assert naive_dt["raw_timestamp"] == "2026-12-01 10:00:01,234"
    assert naive_dt["level"] == "warning"
    assert naive_dt["component"] == "pipeline.sync"

    spark = parse_line("26/12/01 10:00:05 ERROR Executor: lost connection")
    assert spark["timestamp"] is None
    assert spark["raw_timestamp"] == "26/12/01 10:00:05"
    assert spark["level"] == "error"
    assert spark["component"] == "Executor"

    bsd_syslog = parse_line("Dec  1 10:00:01 host-1 scheduler[99]: missed heartbeat")
    assert bsd_syslog["timestamp"] is None
    assert bsd_syslog["raw_timestamp"] == "Dec  1 10:00:01"
    assert bsd_syslog["component"] == "scheduler"

    rfc5424 = parse_line(
        "<134>1 2026-12-01T10:00:01Z host-1 worker[42] - - - started batch"
    )
    assert rfc5424["timestamp"] == "2026-12-01T10:00:01+00:00"
    assert rfc5424["component"] == "worker"

    py_short = parse_line("ERROR:orders.job:boom")
    assert py_short["timestamp"] is None
    assert py_short["level"] == "error"
    assert py_short["component"] == "orders.job"

    unknown = parse_line("totally unstructured diagnostic line")
    assert unknown["timestamp"] is None
    assert unknown["level"] is None
    assert unknown["component"] is None
    assert unknown["message"] == "totally unstructured diagnostic line"


def test_python_and_java_multiline_trace_grouping(tmp_path):
    log_text = (
        "\ufeff"
        "2026-12-01T09:59:58Z INFO [worker] starting job\r\n"
        "2026-12-01T10:00:01Z ERROR [worker] Traceback (most recent call last):\r\n"
        '  File "/app/jobs/normalize.py", line 42, in transform\r\n'
        "    return int(row['parcel_id'])\r\n"
        '  File "/app/jobs/normalize.py", line 88, in run\r\n'
        "    transform(batch)\r\n"
        "ValueError: invalid literal for int(): 'ABC'\r\n"
        "2026-12-01T10:00:02Z INFO [worker] cleanup done\r\n"
        "2026-12-01T10:00:05Z ERROR [spark_job] org.apache.spark.SparkException: Job aborted\r\n"
        "\tat org.apache.spark.sql.execution.QueryExecution.execute(QueryExecution.scala:112)\r\n"
        "Caused by: java.lang.NullPointerException: missing key\r\n"
        "\tat com.example.etl.Parser.parse(Parser.java:77)\r\n"
        "\t... 4 more\r\n"
        "2026-12-01T10:00:06Z INFO [spark_job] stopped\r\n"
    )
    path = tmp_path / "task.log"
    _write(path, log_text.encode("utf-8"))
    records, truncated = parse_log_file(path, "logs/task.log")
    assert truncated is None
    assert len(records) == 5

    py_loc, py_rec = records[1]
    assert py_loc == "logs/task.log#L2-L7"
    assert py_rec["exception_type"] == "ValueError"
    assert py_rec["component"] == "worker"
    assert py_rec["timestamp"] == "2026-12-01T10:00:01+00:00"
    assert py_rec["frames"] == [
        {"file": "/app/jobs/normalize.py", "line": 42, "function": "transform"},
        {"file": "/app/jobs/normalize.py", "line": 88, "function": "run"},
    ]

    java_loc, java_rec = records[3]
    assert java_loc == "logs/task.log#L9-L13"
    assert java_rec["exception_type"] == "java.lang.NullPointerException"
    assert java_rec["caused_by"] == "java.lang.NullPointerException"
    assert java_rec["frames"][0] == {
        "file": "QueryExecution.scala",
        "line": 112,
        "function": "org.apache.spark.sql.execution.QueryExecution.execute",
    }
    assert java_rec["frames"][1] == {
        "file": "Parser.java",
        "line": 77,
        "function": "com.example.etl.Parser.parse",
    }


def test_airflow_prefixed_traceback_and_chained_exception(tmp_path):
    log_text = (
        "[2026-12-01, 10:00:00 UTC] {taskinstance.py:110} INFO - Executing task\n"
        "[2026-12-01, 10:00:01 UTC] {taskinstance.py:120} ERROR - Traceback (most recent call last):\n"
        '[2026-12-01, 10:00:01 UTC] {taskinstance.py:120} ERROR -   File "/dags/ship.py", line 19, in fetch\n'
        "[2026-12-01, 10:00:01 UTC] {taskinstance.py:120} ERROR -     raise KeyError('parcel_id')\n"
        "[2026-12-01, 10:00:01 UTC] {taskinstance.py:120} ERROR - KeyError: 'parcel_id'\n"
        "[2026-12-01, 10:00:01 UTC] {taskinstance.py:120} ERROR - During handling of the above exception, another exception occurred:\n"
        "[2026-12-01, 10:00:01 UTC] {taskinstance.py:120} ERROR - Traceback (most recent call last):\n"
        '[2026-12-01, 10:00:01 UTC] {taskinstance.py:120} ERROR -   File "/dags/ship.py", line 33, in execute\n'
        "[2026-12-01, 10:00:01 UTC] {taskinstance.py:120} ERROR -     fetch()\n"
        "[2026-12-01, 10:00:01 UTC] {taskinstance.py:120} ERROR - RuntimeError: schema drift\n"
        "[2026-12-01, 10:00:02 UTC] {taskinstance.py:130} INFO - Marking task FAILED\n"
    )
    path = tmp_path / "airflow.log"
    _write(path, log_text)
    records, truncated = parse_log_file(path, "logs/airflow.log")
    assert truncated is None
    assert len(records) == 3
    loc, rec = records[1]
    assert loc == "logs/airflow.log#L2-L10"
    assert rec["exception_type"] == "RuntimeError"
    assert len(rec["frames"]) == 2
    assert rec["frames"][0]["line"] == 19
    assert rec["frames"][1]["line"] == 33


@pytest.mark.parametrize("adapter", [FileBundle, DiscoveryBundle])
def test_gcp_cloud_logging_normalization(tmp_path, adapter):
    entries = [
        {
            "timestamp": "2026-12-01T15:30:01+05:30",
            "severity": "ERROR",
            "resource": {"labels": {"job_id": "dataflow-shipments"}},
            "textPayload": (
                "Traceback (most recent call last):\n"
                '  File "/beam/pipe.py", line 51, in process\n'
                "TypeError: expected int"
            ),
        },
        {
            "receiveTimestamp": "2026-12-01T10:00:02Z",
            "severity": "WARNING",
            "resource": {"labels": {"service_name": "ingest-api"}},
            "jsonPayload": {"message": "retrying batch", "run_id": "R7"},
        },
        {
            "timestamp": "2026-12-01T10:00:03Z",
            "severity": "ERROR",
            "logName": "projects/demo/logs/cloudaudit.googleapis.com%2Factivity",
            "protoPayload": {"status": {"message": "PERMISSION_DENIED"}},
        },
    ]
    bundle = tmp_path / "bundle"
    _write(
        bundle / "alert.json",
        json.dumps({"component": "dataflow-shipments", "status": "firing"}),
    )
    _write(
        bundle / "logs/gcp.jsonl",
        "\n".join(json.dumps(e) for e in entries) + "\n",
    )
    fb = adapter(bundle)
    gw = Gateway(fb, tmp_path / "out", "gcp-logs")
    rows = gw.call("read_logs")
    assert len(rows) == 3
    parsed0 = json.loads(rows[0].excerpt)
    assert parsed0["timestamp"] == "2026-12-01T10:00:01+00:00"
    assert parsed0["component"] == "dataflow-shipments"
    assert parsed0["level"] == "error"
    assert parsed0["exception_type"] == "TypeError"
    assert parsed0["frames"][0]["line"] == 51
    assert parsed0["source_locator"] == "logs/gcp.jsonl#0"
    parsed1 = json.loads(rows[1].excerpt)
    assert parsed1["component"] == "ingest-api"
    assert parsed1["run_id"] == "R7"
    assert parsed1["level"] == "warning"
    parsed2 = json.loads(rows[2].excerpt)
    assert parsed2["message"] == "PERMISSION_DENIED"


def test_mixed_timezones_window_filter_and_truncation_gap(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    _write(
        bundle / "alert.json",
        json.dumps(
            {
                "component": "normalize",
                "timestamp": "2026-12-01T10:10:00Z",
                "status": "firing",
                "category": "schema",
            }
        ),
    )
    lines = [
        f"2026-12-01T{10 + (i % 2)}:00:00Z INFO [normalize] heartbeat {i}"
        for i in range(40)
    ]
    lines.insert(0, "2026-12-01T09:59:59-04:00 ERROR [normalize] earlier error")
    lines.insert(1, "2026-12-01 10:00:00 ERROR [normalize] naive timestamp")
    _write(bundle / "logs/worker.log", "\n".join(lines) + "\n")

    fb = FileBundle(bundle, max_log_lines=10)
    gw = Gateway(fb, tmp_path / "out", "trunc-check")
    all_rows = gw.call("read_logs")
    assert len(all_rows) == 10
    assert fb.truncations and fb.truncations[0]["reason"] == "max_log_lines"

    windowed = gw.call(
        "read_logs",
        range=(
            datetime(2026, 12, 1, 9, 59, tzinfo=UTC),
            datetime(2026, 12, 1, 10, 1, tzinfo=UTC),
        ),
    )
    assert all("naive timestamp" not in r.excerpt for r in windowed)
    assert all("earlier error" not in r.excerpt for r in windowed)

    cfg = Settings(
        **{
            **yaml.safe_load((ROOT / "config.yaml").read_text()),
            "max_log_lines": 10,
        }
    )
    p = run(bundle, tmp_path / "out2", cfg)
    assert any("Log truncated" in gap for gap in p.ingestion_gaps)
    assert any("Log truncated" in gap for gap in p.root_cause.missing_evidence)
    assert p.schema_version == "1.2"
    assert p.remediation.type == "escalate" and not p.remediation.applied


def test_template_association_without_run_id(tmp_path):
    bundle = tmp_path / "bundle"
    _write(
        bundle / "alert.json",
        json.dumps(
            {
                "component": "etl",
                "timestamp": "2026-12-01T10:10:00Z",
                "status": "firing",
                "category": "schema",
            }
        ),
    )
    _write(
        bundle / "run_history.json",
        json.dumps(
            [
                {
                    "component": "etl",
                    "status": "success",
                    "timestamp": "2026-12-01T09:05:00Z",
                    "start_time": "2026-12-01T09:00:00Z",
                    "end_time": "2026-12-01T09:05:00Z",
                },
                {
                    "component": "etl",
                    "status": "failed",
                    "timestamp": "2026-12-01T10:05:00Z",
                    "start_time": "2026-12-01T10:00:00Z",
                    "end_time": "2026-12-01T10:05:00Z",
                },
            ]
        ),
    )
    _write(
        bundle / "logs/etl.log",
        "2026-12-01T09:01:00Z INFO [etl] validated 100 rows\n"
        "2026-12-01T09:03:00Z INFO [etl] wrote partition ok\n"
        "2026-12-01T10:01:00Z INFO [etl] validated 120 rows\n"
        "2026-12-01T10:02:00Z ERROR [etl] missing required column parcel_id\n",
    )
    fb = FileBundle(bundle)
    gw = Gateway(fb, tmp_path / "out", "no-run-id")
    events = [
        event(item)
        for tool in ("list_alerts", "get_run_history", "read_logs")
        for item in gw.call(tool)
    ]
    org = gw.ledger.add("get_config", "org_context.yaml", "{}")
    corr = Correlation(events, {}, org)
    assert "log_templates" in corr.diff
    good_t, bad_t = corr.diff["log_templates"]
    assert good_t and bad_t
    assert corr.new_log_templates
    assert any("parcel_id" in t for t in corr.new_log_templates)
    assert all("parcel_id" not in t for t in good_t)


def test_20k_airflow_log_noisy_flood_and_speed(tmp_path):
    bundle = tmp_path / "bundle"
    lines = [
        f"[2026-12-01, 09:{(i // 60) % 60:02d}:{i % 60:02d} UTC] {{etl_task}} INFO - Processed chunk {i}\n"
        for i in range(19_990)
    ]
    lines.extend(
        [
            "[2026-12-01, 10:00:01 UTC] {etl_task} ERROR - Traceback (most recent call last):\n",
            '[2026-12-01, 10:00:01 UTC] {etl_task} ERROR -   File "/dags/orders.py", line 105, in load\n',
            "[2026-12-01, 10:00:01 UTC] {etl_task} ERROR -     parse(record)\n",
            "[2026-12-01, 10:00:01 UTC] {etl_task} ERROR - ValueError: unexpected string in parcel_id\n",
        ]
    )
    lines.extend(
        f"[2026-12-01, 10:01:{i:02d} UTC] {{etl_task}} INFO - Teardown step {i}\n"
        for i in range(6)
    )
    _write(bundle / "logs/airflow.log", "".join(lines))
    _write(
        bundle / "alert.json",
        json.dumps(
            {
                "component": "etl_task",
                "status": "firing",
                "timestamp": "2026-12-01T10:05:00Z",
            }
        ),
    )

    t0 = time.monotonic()
    fb = FileBundle(bundle)
    gw = Gateway(fb, tmp_path / "out", "airflow-20k")
    rows = gw.call("read_logs")
    elapsed = time.monotonic() - t0

    assert elapsed < 10.0, f"20k log ingestion took {elapsed:.2f}s"
    assert len(rows) == 19_997
    assert rows[0].locator == "logs/airflow.log#L1"
    error_rows = [
        json.loads(r.excerpt)
        for r in rows
        if json.loads(r.excerpt).get("exception_type") == "ValueError"
    ]
    assert len(error_rows) == 1
    assert error_rows[0]["source_locator"] == "logs/airflow.log#L19991-L19994"
    assert error_rows[0]["frames"] == [
        {"file": "/dags/orders.py", "line": 105, "function": "load"}
    ]
    assert normalize_structured_log({"message": "ok"}, "x#0")["source_locator"] == "x#0"
