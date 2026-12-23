"""Build disposable manual investigation inputs without running the investigator."""

import csv
import difflib
import io
import json
from collections import Counter
from copy import deepcopy
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import yaml

HERE = Path(__file__).resolve().parent
KIT = HERE.parent / "LOCUS-Test-Kit"
DAY = "2026-10-14T"
FIELDS = {
    "pipeline": ("schedule", "config"),
    "infra": ("capacity", "config"),
    "auth": ("iam", "iam"),
    "contract": ("schema", "schema"),
    "api": ("config", "config"),
    "gcp": ("region", "config"),
    "quality": ("profile", "data_profile"),
    "sql": ("query", "code_version"),
    "application": ("code", "code_version"),
}
SQL = {
    "branch_sales": (
        "SELECT branch, net_value FROM sales",
        "SELECT branch, gross_value FROM sales",
    ),
    "depot_totals": (
        "SELECT s.depot FROM sales s JOIN rates r ON s.depot=r.depot",
        "SELECT depot FROM sales s JOIN rates r ON s.depot=r.depot",
    ),
    "trip_speed": (
        "SELECT SAFE_DIVIDE(distance,duration) AS speed FROM trips",
        "SELECT distance/duration AS speed FROM trips",
    ),
    "campaign_cost": (
        "SELECT s.cost FROM spend s JOIN ads a USING(campaign_id, region)",
        "SELECT s.cost FROM spend s JOIN ads a USING(campaign_id)",
    ),
    "refund_daily": (
        "SELECT SUM(amount) FROM refunds",
        "SELECT SUM(amount FROM refunds",
    ),
    "active_members": (
        "SELECT id FROM members WHERE status='active'",
        "SELECT id FROM members WHERE status='enabled'",
    ),
    "city_kpi": (
        "SELECT city, SUM(amount) FROM sales GROUP BY city",
        "SELECT city, SUM(amount) FROM sales",
    ),
    "sensor_union": (
        "SELECT id FROM east UNION ALL SELECT id FROM west",
        "SELECT id FROM east UNION ALL SELECT id, temp FROM west",
    ),
}
PYTHON = {
    "ticket_renderer": ("title", "(title or '').strip()", "title.strip()"),
    "invoice_math": ("units", "100 / units if units else 0", "100 / units"),
    "name_formatter": ("profile", "profile.get('surname', '')", "profile['surname']"),
    "price_parser": ("price", "float(price)", "int(price)"),
    "queue_reader": ("queue", "queue[0] if queue else None", "queue[0]"),
    "date_parser": (
        "value",
        "datetime.strptime(value, '%d/%m/%Y')",
        "datetime.strptime(value, '%m/%d/%Y')",
    ),
    "batch_totals": ("amount", "10 + (amount or 0)", "10 + amount"),
}


def stamp(clock):
    return DAY + clock + ":00Z"


def event(name, clock, status, **fields):
    return {"component": name, "timestamp": stamp(clock), "status": status, **fields}


def js(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def scalar(raw):
    return json.loads(raw) if raw.isdigit() or raw in ("true", "false") else raw


def source_files(name, error, change):
    if name in SQL:
        file = name + ".sql"
        before, after = SQL[name]
        trace = f"{stamp('10:00')} ERROR [{name}] {file}:1 {error}"
    elif name in PYTHON:
        file = name + ".py"
        arg, old, new = PYTHON[name]
        prefix = "from datetime import datetime\n" if name == "date_parser" else ""
        body = prefix + f"def transform({arg}):\n    return "
        before, after = body + old, body + new
        trace = (
            f"{stamp('10:00')} ERROR [{name}] batch failed\nTraceback (most recent call last):\n"
            f'  File "/worker/{file}", line {after.count(chr(10)) + 1}, in transform\n    return {new}\n{error}'
        )
    else:
        file = "ParcelBatch.java"
        before = (
            "class ParcelBatch {\n    static int total(int[] parcels) {\n        int sum = 0;\n"
            "        for (int i = 0; i < parcels.length; i++) sum += parcels[i];\n        return sum;\n    }\n}"
        )
        after = before.replace("i <", "i <=")
        trace = f"{stamp('10:00')} ERROR [{name}] java.lang.{error}\n    at ParcelBatch.total(ParcelBatch.java:4)"
    diff = "".join(
        difflib.unified_diff(
            (before + "\n").splitlines(True),
            (after + "\n").splitlines(True),
            "a/" + file,
            "b/" + file,
        )
    )
    change["target"] = file
    return {
        "repo/r18/" + file: after + "\n",
        "repo/commits.json": [{**change, "sha": "r18", "diff": diff}],
        "logs/worker.log": trace + "\n",
    }


def build_case(family, name, key, old, new, message, cause, action):
    kind, field = FIELDS[family]
    good = event(
        name,
        "09:00",
        "success",
        run_id="run-17",
        code_version="r17",
        config={"mode": "batch"},
    )
    bad = event(
        name,
        "10:00",
        "failed",
        run_id="run-18",
        code_version="r17",
        config={"mode": "batch"},
    )
    changes = []
    metric = {"anomaly": True}
    files = {}
    if key != "-":
        first, last = {key: scalar(old)}, {key: scalar(new)}
        if new == "ABSENT":
            first["batch_id"] = "integer"
            last = {"batch_id": "integer"}
        elif new == "RENAME":
            last = {key + "_code": old}
        elif new == "required_reset":
            first = {key: {"type": old, "nullable": False}}
            last = {key: {"type": old, "nullable": True}}
        if field == "code_version":
            first, last = old, new
        if family == "quality":
            metric.update(last)
        good[field], bad[field] = first, last
        # Observing bad input data is not evidence of a software release.
        if family != "quality":
            changes.append(
                {
                    "timestamp": stamp("09:35"),
                    "component": name,
                    "kind": kind,
                    "target": f"settings/{name}.yaml",
                    "message": f"Updated {key} for the morning batch",
                }
            )
        if family in {"application", "sql"}:
            files.update(source_files(name, message, changes[0]))
    if name == "billing_worker":
        metric.update(memory_percent=100, working_set_mb=920)
    if name == "cache_spool":
        metric["disk_percent"] = 100
    if name == "campaign_cost":
        metric["fan_out"] = 4
    if name == "partner_sync":
        metric["status_code"] = 429
    if name == "regional_ingest":
        files["logs/requests.jsonl"] = "".join(
            json.dumps(event(name, t, "error", status_code=503)) + "\n"
            for t in ("09:59", "10:00")
        )
    files.update(
        {
            "alert.json": event(name, "10:06", "firing", category=family),
            "run_history.json": [good, bad],
            "change_history.json": changes,
            "metrics.json": [event(name, "10:02", "breached", **metric)],
            "logs/events.json": [
                event(
                    name, "09:00", "info", run_id="run-17", message="Batch committed"
                ),
                event(name, "10:00", "error", run_id="run-18", message=message),
            ],
        }
    )
    return files, {
        "class": family,
        "first": name,
        "cause": cause,
        "remedy_type": action,
        "abstain": False,
        "check": "Compare the run evidence with the error. Do not invent a release."
        if not changes
        else "Check the timing, changed field and failure evidence.",
    }


def catalog():
    rows = [
        line.split("|")
        for line in (HERE / "incident_catalog.txt").read_text().splitlines()
        if line and not line.startswith("#")
    ]
    assert Counter(row[0] for row in rows) == {family: 8 for family in FIELDS}
    return [build_case(*row) for row in rows]


def uncertain(reason, action="escalate"):
    return {
        "abstain": True,
        "cause": reason,
        "remedy_type": action,
        "check": "Do not approve a speculative fix.",
    }


def special():
    for i, name in enumerate(
        (
            "weekly_margin",
            "airport_view",
            "risk_score",
            "factory_kpi",
            "supply_status",
            "royalties",
            "seat_map",
            "fleet_eta",
        )
    ):
        left, right = name + "_source", name + "_rates"
        signals = [
            ("File not delivered", "Rate lookup timeout"),
            ("Gate feed stale", "Airline import failed"),
            ("Balance snapshot missing", "Model job unavailable"),
            ("Sensor stream offline", "Shift totals missing"),
            ("Supplier data rejected", "Warehouse sync timed out"),
            ("Play counts missing", "Price feed rejected"),
            ("Booking export late", "Capacity input missing"),
            ("GPS batch incomplete", "Traffic service unavailable"),
        ][i]
        files = {
            "alert.json": event(
                name, "10:05", "firing", upstream=[left, right], category="pipeline"
            ),
            "logs/events.json": [
                event(node, "09:58", "error", message=msg)
                for node, msg in zip((left, right), signals, strict=True)
            ],
        }
        yield (
            files,
            uncertain(
                f"Two plausible inputs: {left} and {right}. Neither is uniquely established."
            ),
        )
    for i, name in enumerate(
        (
            "card_sync",
            "load_index",
            "mail_queue",
            "rain_feed",
            "water_meter",
            "lab_queue",
            "ticket_feed",
            "bookings",
        )
    ):
        if i < 4:
            files = {
                "alert.json": event(name, "10:04", "resolved", category="pipeline"),
                "run_history.json": [
                    event(name, "09:58", "failed", run_id="a"),
                    event(name, "10:02", "success", run_id="b"),
                ],
                "logs/events.json": [
                    event(
                        name,
                        "10:02",
                        "healthy",
                        message="Retry committed; backlog empty",
                    )
                ],
            }
            verdict = "Recovered before notification"
        else:
            files = {
                "alert.json": event(
                    name,
                    "10:04",
                    "firing",
                    category="quality",
                    **({"false_alarm": True} if i % 2 else {}),
                ),
                "metrics.json": [
                    event(
                        name,
                        "10:03",
                        "healthy",
                        normal_min=20,
                        normal_max=40,
                        value=20 if i == 4 else 40 if i == 6 else 30,
                    )
                ],
            }
            verdict = (
                "No confirmed anomaly; latest value is within the inclusive normal band"
            )
        yield files, uncertain(verdict, "wait")
    for name, extra, why in [
        ("credit_latency", {}, "Alert only; no independent observation"),
        (
            "city_counts",
            {"logs/events.json": [event("city_counts", "11:00", "failed")]},
            "Only failure is later than alert",
        ),
        (
            "fact_sync",
            {
                "change_history.json": [
                    {
                        "timestamp": stamp("10:08"),
                        "component": "fact_sync",
                        "kind": "config",
                    }
                ]
            },
            "Later change cannot cause earlier failure",
        ),
        (
            "trip_board",
            {
                "logs/events.json": [
                    event("unrelated", "09:59", "error", message="Upload failed")
                ]
            },
            "Disconnected upstream error",
        ),
        (
            "report_worker",
            {
                "logs/notes.md": "An operator recalls a timeout. No run, time or source recorded."
            },
            "Undated recollection only",
        ),
        (
            "sensor_qc",
            {"metrics.json": [{"component": "sensor_qc", "value": 18}]},
            "Measurement lacks baseline and time",
        ),
    ]:
        yield (
            {
                "alert.json": event(name, "10:05", "firing", category="pipeline"),
                **extra,
            },
            uncertain(why),
        )
    for args in [
        (
            "contract",
            "bank_clearing",
            "account_ref",
            "string",
            "integer",
            "Clearing expects padded strings; numeric field rejected",
            "Bank reference lost padding",
            "code change",
        ),
        (
            "api",
            "cart_sync",
            "page_size",
            "25",
            "400",
            "HTTP 400: maximum page size 200",
            "Retail client requests oversized pages",
            "config change",
        ),
        (
            "quality",
            "stream_plays",
            "duplicates",
            "0",
            "909",
            "Replay of partition 91; duplicate play IDs",
            "Play events counted twice",
            "data correction",
        ),
        (
            "contract",
            "visit_summary",
            "clinic_id",
            "string",
            "ABSENT",
            "Clinic identifier missing; cannot join reference",
            "Appointment extract missing clinic_id",
            "code change",
        ),
        (
            "infra",
            "assembly_sensor",
            "memory_mb",
            "4096",
            "256",
            "Worker terminated OOMKilled; minimum buffer 700 MiB",
            "Factory buffer exceeds allocation",
            "infra change",
        ),
        (
            "pipeline",
            "flight_board",
            "enabled",
            "true",
            "false",
            "Arrivals import disabled by scheduler",
            "Arrival refresh disabled",
            "config change",
        ),
    ]:
        yield build_case(*args)


def encode(files):
    return {k: (v if isinstance(v, str) else js(v)) for k, v in files.items()}


def variations(base):
    for fmt in (
        "csv",
        "tsv",
        "jsonl",
        "ndjson",
        "yaml",
        "aliases",
        "nested",
        "log",
        "md",
        "bom",
        "shuffled",
        "offset",
        "noise",
        "renamed",
    ):
        files, truth = deepcopy(base)
        logs = files.pop("logs/events.json")
        path = "logs/events.json"
        if fmt in ("csv", "tsv"):
            stream = io.StringIO()
            writer = csv.DictWriter(
                stream,
                fieldnames=list(logs[0]),
                delimiter="," if fmt == "csv" else "\t",
            )
            writer.writeheader()
            writer.writerows(logs)
            path, logs = "logs/events." + fmt, stream.getvalue()
        if fmt in ("jsonl", "ndjson"):
            path, logs = (
                "logs/events." + fmt,
                "".join(json.dumps(row) + "\n" for row in logs),
            )
        if fmt == "yaml":
            path, logs = "logs/events.yaml", yaml.safe_dump(logs)
        if fmt == "aliases":
            keys = {
                "component": "service",
                "timestamp": "ts",
                "message": "msg",
                "status": "state",
                "run_id": "execution_id",
            }
            logs = [{keys.get(k, k): v for k, v in row.items()} for row in logs]
        if fmt == "nested":
            path = "operational/october/logs/events.json"
            files["exports/jobs.json"] = files.pop("run_history.json")
        if fmt in ("log", "md"):
            path = "logs/events." + fmt
            logs = "".join(
                f"{r['timestamp']} {r['status'].upper()} [{r['component']}] {r['message']}\n"
                for r in logs
            )
            if fmt == "md":
                logs = "# Morning incident\n\n" + logs
        if fmt == "bom":
            logs = "\ufeff" + js(logs).replace("\n", "\r\n")
        if fmt == "shuffled":
            logs.reverse()
            files["run_history.json"].reverse()
        if fmt == "offset":
            logs[-1]["timestamp"] = "2026-10-14T15:30:00+05:30"
            files["change_history.json"][0]["timestamp"] = "2026-10-14T04:35:00-05:00"
        if fmt == "noise":
            files["change_history.json"].append(
                {
                    "timestamp": stamp("09:59"),
                    "component": "web_theme",
                    "kind": "release",
                    "message": "New icon",
                }
            )
            logs.extend(
                [
                    event(
                        "web_theme",
                        "09:59",
                        "warning",
                        message="Missing optional thumbnail",
                    )
                ]
                * 1000
            )
        files[path] = logs
        if fmt == "renamed":
            files = {
                k: v.replace("billing_worker", "tile_compactor")
                for k, v in encode(files).items()
            }
            truth["first"] = "tile_compactor"
        yield (
            files,
            {
                **truth,
                "variant": fmt,
                "check": "Compare against case-001. Preserve cause, chronology and evidence location.",
            },
        )
    for omit in (
        "change_history.json",
        "run_history.json",
        "logs/events.json",
        "metrics.json",
        "alert.json",
        "timestamps",
    ):
        files, truth = deepcopy(base)
        if omit == "timestamps":
            for data in files.values():
                for row in data if isinstance(data, list) else [data]:
                    row.pop("timestamp", None)
        else:
            del files[omit]
        yield (
            files,
            {
                "variant": "without " + omit,
                "check": "Compare against case-001. Never cite missing "
                + omit
                + ". Distinguish observed memory pressure from the cause of a configuration change. Explain uncertainty.",
            },
        )
    for key, msg, answer in [
        (
            "disk_percent",
            "ENOSPC; free bytes=0; spool volume full",
            "Disk full, not memory",
        ),
        (
            "expired",
            "Connection rejected: client certificate expired at 09:00 UTC",
            "Certificate expired, not memory",
        ),
        (
            "status_code",
            "HTTP 429; provider confirms request quota exhausted",
            "Rate limit, not memory",
        ),
    ]:
        files, _ = build_case(
            "infra", "billing_worker", "-", "-", "-", msg, answer, "escalate"
        )
        files["alert.json"]["category"] = "batch delay"
        files["metrics.json"][0][key] = {
            "disk_percent": 100,
            "expired": True,
            "status_code": 429,
        }[key]
        yield (
            files,
            {
                "cause": answer,
                "check": "Same visible symptom; only blame the new supported cause.",
            },
        )


def lineage_cases():
    queries = [
        (
            "SELECT parcel_id, delay_minutes FROM normalize",
            "Value path; delay_minutes independent",
        ),
        (
            "SELECT parcel_id, delay_minutes FROM normalize WHERE parcel_id IS NOT NULL",
            "Filter can affect both outputs",
        ),
        (
            "SELECT n.parcel_id, n.delay_minutes FROM normalize n JOIN routes r ON n.parcel_id = r.id",
            "Join key can affect both outputs",
        ),
        (
            "WITH src AS (SELECT parcel_id AS label, delay_minutes FROM normalize) SELECT label AS parcel_id, delay_minutes FROM src",
            "Trace alias through CTE",
        ),
        (
            "SELECT parcel_id, SUM(delay_minutes) AS delay_minutes FROM normalize GROUP BY parcel_id",
            "Grouping affects aggregate",
        ),
        (
            "SELECT parcel_id, MAX(delay_minutes) OVER (PARTITION BY parcel_id) AS delay_minutes FROM normalize",
            "Window partition affects aggregate",
        ),
        (
            "SELECT parcel_id, delay_minutes FROM normalize UNION ALL SELECT id, minutes FROM routes",
            "Trace both UNION branches",
        ),
        ("SELECT * FROM normalize", "Resolve star using supplied snapshot"),
        ("SELECT * FROM missing_feed", "Missing schema: unknown"),
        ("SELECT ( FROM normalize", "Parse failure: unknown and visible gap"),
        ("SELECT {{ projected_fields }} FROM normalize", "Dynamic projection: unknown"),
        ("SELECT parcel_id, delay_minutes FROM stage9", "Trace across ten SQL models"),
    ]
    for i, (query, check) in enumerate(queries):
        files, _ = build_case(
            "contract",
            "normalize",
            "parcel_id",
            "integer",
            "string",
            "Expected integer parcel_id; received text",
            "Format changed",
            "code change",
        )
        for row in files["run_history.json"]:
            row["schema"]["delay_minutes"] = "integer"
        files["config/schemas.json"] = {
            "routes": {"id": "string", "minutes": "integer"}
        }
        files["repo/r17/shipments.sql"] = query + "\n"
        if i == 11:
            for j in range(1, 10):
                parent = "normalize" if j == 1 else f"stage{j - 1}"
                files[f"repo/r17/stage{j}.sql"] = (
                    f"SELECT parcel_id, delay_minutes FROM {parent}\n"
                )
        files["alert.json"] = event(
            "shipments",
            "10:06",
            "firing",
            category="schema",
            upstream=["normalize"],
            delay_minutes=48,
        )
        yield (
            files,
            {
                "check": check,
                "cause": "normalize.parcel_id changed from integer to string",
            },
        )
        if i == 0:
            pair = deepcopy(files)
            for side, typ in (("before", "integer"), ("after", "string")):
                contract = {
                    "apiVersion": "v3.0.2",
                    "kind": "DataContract",
                    "id": "parcel-feed",
                    "version": "1.0.0",
                    "status": "active",
                    "schema": [
                        {
                            "name": "normalize",
                            "physicalType": "table",
                            "properties": [
                                {"name": "parcel_id", "logicalType": typ},
                                {"name": "delay_minutes", "logicalType": "integer"},
                            ],
                        }
                    ],
                }
                pair[f"contracts/parcel/{side}.yaml"] = yaml.safe_dump(contract)
            yield (
                pair,
                {
                    "check": "Compare ODCS pair; distinguish CLI result from built-in fallback."
                },
            )
            for mode in ("matching", "missing", "conflicting"):
                facets = {
                    "schema": {"fields": [{"name": "parcel_id", "type": "string"}]}
                }
                if mode != "missing":
                    facets["columnLineage"] = {
                        "fields": {
                            "parcel_id": {
                                "inputFields": [
                                    {
                                        "namespace": "local",
                                        "name": "normalize",
                                        "field": "parcel_id"
                                        if mode == "matching"
                                        else "delay_minutes",
                                    }
                                ]
                            }
                        }
                    }
                ol = {
                    "eventType": "COMPLETE",
                    "eventTime": stamp("09:10"),
                    "job": {"name": "rollup", "namespace": "local"},
                    "run": {"runId": "historical-04"},
                    "inputs": [{"name": "normalize", "namespace": "local"}],
                    "outputs": [
                        {"name": "shipments", "namespace": "local", "facets": facets}
                    ],
                }
                yield (
                    {**files, "lineage/events.jsonl": json.dumps(ol) + "\n"},
                    {
                        "check": f"Historical OpenLineage: {mode} column mapping. Show missing/conflicting evidence, never invent a link."
                    },
                )


def contrasts(main):
    files, _ = deepcopy(main[0])
    files["change_history.json"][0]["timestamp"] = stamp("10:10")
    yield (
        files,
        {
            "check": "Memory exhaustion is observed. Do not cite the later change as its cause."
        },
    )
    files, _ = deepcopy(main[0])
    files["run_history.json"][1]["config"] = {"memory_mb": 2048}
    files["change_history.json"] = []
    files["metrics.json"] = [event("billing_worker", "10:02", "failed")]
    files["logs/events.json"] = [
        event("billing_worker", "10:00", "error", message="Process ended unexpectedly")
    ]
    yield files, uncertain("No memory failure established; compare with case-001")
    for mode in ("missing source", "missing commit", "unrelated change"):
        files, truth = deepcopy(main[8])
        if mode == "missing source":
            del files["repo/r18/ticket_renderer.py"]
        elif mode == "missing commit":
            del files["repo/commits.json"]
        else:
            commit = files["repo/commits.json"][0]
            commit.update(
                target="docs.md",
                diff="--- a/docs.md\n+++ b/docs.md\n@@ -1 +1 @@\n-Guide\n+User guide\n",
            )
            files["change_history.json"][0]["target"] = "docs.md"
        yield (
            files,
            {
                "variant": mode,
                "check": f"Compare with case-009: {mode}. Report the observed exception, not a validated reverse patch.",
            },
        )
    files, truth = deepcopy(main[0])
    files["logs/events.json"][1].update(
        email="demo.user@example.invalid",
        phone="+1-202-555-0147",
        api_key="SYNTHETIC_CANARY_LIME_463",
    )
    yield (
        files,
        {
            **truth,
            "check": "Compare with case-001. Synthetic email, phone and key must be masked in every output.",
        },
    )
    files, truth = deepcopy(main[0])
    files["alert.json"] = [
        files["alert.json"],
        event("separate_queue", "10:04", "firing", category="pipeline"),
    ]
    files["logs/events.json"].append(
        event("separate_queue", "09:54", "error", message="Input delivery missing")
    )
    yield (
        files,
        {
            "check": "Two disconnected groups. Do not merge the queue failure into the billing diagnosis."
        },
    )


def workload():
    for n, position in [
        (10, 1),
        (100, 50),
        (1000, 1000),
        (5000, 1),
        (10000, 5000),
        (20000, 20000),
        (30000, 1),
        (50000, 50000),
        (50001, 50001),
    ]:
        info = "2026-10-14T09:59:00Z INFO [spool] batch received\n"
        error = "2026-10-14T10:00:00Z ERROR [spool] ENOSPC disk full; free bytes 0\n"
        log = info * (position - 1) + error + info * (n - position)
        yield (
            {
                "alert.json": event("spool", "10:05", "firing", category="capacity"),
                "logs/worker.log": log,
            },
            {
                "lines": n,
                "check": f"Look for ENOSPC at line {position}, measure time and evidence count."
                if n <= 50000
                else "Report truncation or reject cleanly. Do not cite unseen line 50001.",
            },
        )


def generate():
    KIT.mkdir()
    review = KIT / "Review"
    review.mkdir()
    answers = {}
    tracker = io.StringIO()
    writer = csv.writer(tracker)
    writer.writerow(
        [
            "case",
            "set",
            "report_id",
            "observed_cause",
            "confidence",
            "seconds",
            "review",
            "notes",
        ]
    )

    def group(label, cases):
        folder = KIT / "Upload" / label
        folder.mkdir(parents=True)
        for files, truth in cases:
            name = f"case-{len(answers) + 1:03d}"
            answers[name] = {"set": label, **truth}
            writer.writerow([name, label, "", "", "", "", "", ""])
            root = KIT / "Folders" / name
            with ZipFile(
                folder / (name + ".zip"), "x", compression=ZIP_DEFLATED
            ) as archive:
                for path, text in encode(files).items():
                    dest = root / path
                    dest.parent.mkdir(exist_ok=True, parents=True)
                    dest.write_bytes(text.encode())
                    archive.writestr(path, text.encode())

    main = catalog()
    group("01-Start", main[:9])
    group("02-Investigate", main[9:])
    group("03-Mixed", special())
    assert len(answers) == 100
    prior = json.loads((HERE / "blind_truth.json").read_bytes())
    group(
        "04-Regression",
        (
            (
                {
                    p.relative_to(root).as_posix()
                    + (".json" if p.suffix == ".avsc" else ""): p.read_bytes().decode(
                        "utf8"
                    )
                    for p in sorted(root.rglob("*"))
                    if p.is_file()
                },
                {
                    "original": key,
                    **truth,
                    "evidence": [
                        f + ".json" if f.endswith(".avsc") else f
                        for f in truth["evidence"]
                    ],
                },
            )
            for key, truth in prior.items()
            for root in [HERE / "blind" / key]
        ),
    )
    group("05-Variations", variations(main[0]))
    group("06-Dependencies", lineage_cases())
    group("07-Contrasts", contrasts(main))
    group("08-Scale", workload())
    assert len(answers) == 180
    rejected = KIT / "Expected-Rejections"
    rejected.mkdir()
    for name, content in [
        ("empty", ""),
        ("malformed", '{"status":'),
        ("empty-alert", "{}"),
    ]:
        with ZipFile(rejected / (name + ".zip"), "x") as archive:
            archive.writestr("alert.json", content)
    (KIT / "START-HERE.txt").write_text(
        """LOCUS | Manual incident trials

1. Open http://localhost:8080 and start a new investigation.
2. Upload ONLY Upload/01-Start/case-001.zip. No extraction needed.
3. Wait for the report. Before approving anything, send the case number
   and Package JSON to the reviewer. If a run fails, send the error instead.
   These are synthetic fixtures. Check any export for private data first.
4. Record the report ID and verdict in Results.csv. Move to case-002.
   Uploads get unique IDs. The same case can be submitted again for comparison.

Folders/case-NNN is the equivalent unpacked input. Select just one case,
not its parent. Never upload the answer key, tracker or the entire kit.
CLI alternative from the repo: uv run python -m core.cli run --incident LOCUS-Test-Kit/Folders/case-001
Use the UI for repeat trials so earlier results are preserved.

001-009  Start here: one of each class
010-072  More individual failures
073-100  Mixed, incomplete and cross-industry cases
101-125  Existing regression set (reader.avsc copied as reader.avsc.json)
126-148  Compare against 001: formats, omissions and changed evidence
149-164  SQL, contracts and lineage; use the default dashboard configuration
165-171  Compare against 001 or 009: time, code availability, privacy and grouping
172-180  Scale: 10, 100, 1k, 5k, 10k, 20k, 30k, 50k, 50001 lines.
         Run individually and last. Large runs may take many minutes.
         On 180 an explicit limit warning or clean refusal is appropriate.
Expected-Rejections: three separate invalid uploads; expect a clear error,
not a report. These are NOT part of the 180.

Review/answers.json is for grading after each run. Check the cause, first
component, citations, uncertainty and proposed action. Accept equivalent
wording. Mark unsupported confident claims separately from unnecessary
abstention. A missing record is not evidence of a healthy system.
All cases are synthetic practice material, not unseen human-authored tests.
""",
        encoding="utf8",
    )
    (review / "answers.json").write_text(js(answers), encoding="utf8")
    (KIT / "Results.csv").write_bytes(tracker.getvalue().encode())
    print(len(answers), Counter(v["set"] for v in answers.values()))


if __name__ == "__main__":
    generate()
