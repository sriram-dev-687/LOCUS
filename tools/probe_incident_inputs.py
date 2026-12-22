"""Exercise alternate incident inputs with live Ollama, without touching saved investigations."""

import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from core.graph import ROOT, run


def cases():
    fixture = ROOT / "incidents" / "shipment-delay"
    alert = json.loads((fixture / "alert.json").read_text(encoding="utf-8"))
    yield "baseline", True, alert
    yield "array", True, [alert]
    yield "unlabelled-log", True, alert
    yield "different-names", True, alert
    yield "later-change", True, alert
    yield "alert-only", False, alert
    yield "resolved-only", False, {**alert, "status": "resolved", "delay_minutes": 0}
    yield "wrapped", True, {"alerts": [alert]}
    yield (
        "aliases",
        True,
        {
            "service": alert["component"],
            "event_time": alert["timestamp"],
            "kind": alert["category"],
            "state": alert["status"],
            "depends_on": alert["upstream"],
            "delay_minutes": alert["delay_minutes"],
        },
    )
    yield "no-lineage", True, {k: v for k, v in alert.items() if k != "upstream"}
    yield "ticket-only", False, {"description": "Shipment data is 48 minutes late."}
    yield "renamed-file", True, alert
    yield "logs-only", False, None
    yield (
        "decoy-first",
        True,
        [
            {
                "component": "unrelated",
                "status": "healthy",
                "timestamp": alert["timestamp"],
            },
            alert,
        ],
    )


def main():
    fixture = ROOT / "incidents" / "shipment-delay"
    print(
        "case | assessment | class | first component | confidence | diagnosis | model tokens"
    )
    failures = []
    with TemporaryDirectory() as tmp:
        for name, full, alert in cases():
            folder = Path(tmp) / name
            if full:
                shutil.copytree(fixture, folder)
            else:
                folder.mkdir()
            if alert is None:
                shutil.copytree(fixture / "logs", folder / "logs")
            else:
                path = folder / "alert.json"
                path.write_text(json.dumps(alert), encoding="utf-8")
                if name == "renamed-file":
                    path.rename(folder / "notification.json")
            if name == "unlabelled-log":
                logs = folder / "logs" / "events.json"
                rows = json.loads(logs.read_text(encoding="utf-8"))
                for row in rows:
                    row.pop("category", None)
                logs.write_text(json.dumps(rows), encoding="utf-8")
            elif name == "different-names":
                for sql in folder.rglob("*.sql"):
                    sql.write_text(
                        sql.read_text().replace("normalize", "transform_orders")
                    )
                    if sql.stem == "shipments":
                        sql.rename(sql.with_name("orders.sql"))
                for path in folder.rglob("*.json"):
                    text = path.read_text(encoding="utf-8")
                    text = text.replace('"shipments"', '"orders"')
                    text = text.replace('"normalize"', '"transform_orders"')
                    path.write_text(text, encoding="utf-8")
            elif name == "later-change":
                history = folder / "change_history.json"
                changes = json.loads(history.read_text(encoding="utf-8"))
                changes[0]["timestamp"] = "2026-12-01T10:05:00Z"
                history.write_text(json.dumps(changes), encoding="utf-8")
            result = run(folder, Path(tmp) / ("out-" + name))
            d = result.detection
            c = result.root_cause.confidence
            print(
                name,
                d.assessment,
                d.failure_class,
                d.first_affected_component,
                f"{c.band} {c.value:.2f}",
                result.root_cause.cause,
                result.usage.tokens_out,
                flush=True,
                sep=" | ",
            )

            ok = result.usage.inference == "completed" and result.usage.tokens_out > 0
            if name in {
                "alert-only",
                "ticket-only",
                "resolved-only",
                "logs-only",
                "no-lineage",
                "later-change",
            }:
                ok &= (
                    c.band == "LOW"
                    and bool(result.root_cause.missing_evidence)
                    and result.root_cause.cause == "Cause unresolved"
                )
                if name in {"alert-only", "ticket-only"}:
                    ok &= (
                        d.assessment == "insufficient evidence"
                        and d.is_real_incident is None
                    )
                if name == "resolved-only":
                    ok &= d.assessment == "recovered"
                if name == "no-lineage":
                    ok &= any("Dependency" in g for g in result.ingestion_gaps)
                if name == "logs-only":
                    ok &= d.first_affected_component == "normalize"
            else:
                expected = (
                    "transform_orders" if name == "different-names" else "normalize"
                )
                ok &= (
                    c.band == "HIGH"
                    and d.failure_class == "contract"
                    and d.first_affected_component == expected
                    and "parcel_id" in result.root_cause.cause
                )
                if name == "decoy-first":
                    ok &= any(g["component"] == "unrelated" for g in d.other_groups)
            if not ok:
                failures.append(name)
    if failures:
        raise SystemExit("Failed checks: " + ", ".join(failures))
    print("All 14 cases passed")


if __name__ == "__main__":
    main()
