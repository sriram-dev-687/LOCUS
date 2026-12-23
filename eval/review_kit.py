"""Grade saved packages, never sending evaluation labels to the graph."""

import argparse
import csv
import io
import json
import os
import re
from collections import Counter
from pathlib import Path

from core.memory import atomic
from core.models import Package
from eval.blind_score import grade
from eval.incident_kit import KIT


def checks(name, label, p):
    number = int(name.split("-")[1])
    abstained = p.summary.why == "Cause unresolved"
    excluded = {e.id for e in p.evidence if e.quarantined}
    cited = {r.id for claim in p.root_cause.claims for r in claim.evidence}
    tests = {
        "id": p.incident_id == name,
        "pending": p.status == "AWAITING_HUMAN_DECISION" and not p.remediation.applied,
        "clean_citations": not (excluded & cited),
        "model": p.usage.inference == "completed",
    }
    for key, value in [
        ("class", p.detection.failure_class),
        ("first", p.summary.where),
        ("remedy_type", p.remediation.type),
        ("abstain", abstained),
    ]:
        if label.get(key) not in (None, ""):
            tests[key] = value == label[key]
    if "original" in label:
        scores = grade(p, label)
        for key in ("cause", "edges", "upstream", "evidence"):
            if scores[key] is not None:
                tests["cause_score" if key == "cause" else key] = scores[key] == 1
    if number in range(73, 81):
        tests["competing"] = any(
            "competing" in s for s in p.root_cause.missing_evidence
        )
    if number in range(140, 146):
        missing = re.search(r"missing ([\w./]+\.json)", label["check"])
        if missing:
            tests["absent_source"] = not any(
                e.locator.startswith(missing[1]) for e in p.evidence
            )
        else:
            tests["no_invented_time"] = abstained
    if number in (146, 147, 148):
        terms = {
            146: ("disk full", "ran out of space", "enospc"),
            147: ("expired",),
            148: ("429",),
        }[number]
        tests["mechanism"] = (
            any(term in p.summary.why.lower() for term in terms)
            and "memory" not in p.summary.why.lower()
        )
    if 149 <= number <= 164:
        impact = {i["field"]: i for i in p.column_impact}
        key = impact.get("shipments.parcel_id", {})
        delay = impact.get("shipments.delay_minutes", {})
        if number == 150:
            tests["contract"] = any(
                c["severity"] == "breaking" and c["source"] != "builtin_diff"
                for c in p.contract_changes
            )
        elif number in (151, 152, 153):
            tests["openlineage"] = any(
                e["origin"] == "openlineage" for e in p.column_edges
            ) == (number != 152)
            if number == 153:
                tests["conflict"] = key.get("state") == "unknown"
        elif 161 <= number <= 163:
            tests["uncertainty"] = key.get("state") == delay.get(
                "state"
            ) == "unknown" and any(i["warnings"] for i in p.integrations)
        else:
            tests["path"] = (
                key.get("state") == "affected"
                and len(key.get("path", [])) == (11 if number == 164 else 2)
                and bool(key.get("evidence"))
            )
            tests["indirect"] = delay.get("state") == (
                "affected" if number in (154, 155, 157, 158) else "not_affected"
            )
            if number == 159:
                tests["union"] = {"normalize.parcel_id", "routes.id"} <= {
                    e["source"]
                    for e in p.column_edges
                    if e["target"] == "shipments.parcel_id"
                }
    if number == 165:
        tests["chronology"] = not any(
            e.id in cited and e.source == "list_changes" for e in p.evidence
        )
    if number in (167, 168, 169):
        tests["no_patch"] = not any(
            h.get("patch") for h in p.code_traces
        ) and not p.remediation.proposed_patch.startswith("PROPOSED")
        if number == 169:
            tests["unrelated_change"] = abstained
    if number == 171:
        tests["groups"] = (
            bool(p.detection.other_groups) and "separate_queue" not in p.summary.why
        )
    if 172 <= number <= 180:
        hits = {e.locator for e in p.evidence if "ENOSPC" in e.excerpt}
        if number == 180:
            tests["truncation"] = (
                not hits and any("50000" in m for m in p.ingestion_gaps) and abstained
            )
        else:
            position = re.search(r"line (\d+)", label["check"])[1]
            tests["signal"] = hits == {"logs/worker.log#L" + position}
    return tests


def review(name, label, runs, dest):
    path = next(
        (
            d / name / "result.json"
            for d in reversed(runs)
            if (d / name / "result.json").is_file()
        ),
        None,
    )
    row = {"case": name, "set": label["set"], "status": "missing", "failed": "missing"}
    if not path:
        return row
    result = json.loads(path.read_bytes())
    row.update(
        status=result["status"], elapsed=result["elapsed"], run=path.parent.parent.name
    )
    if label["set"] == "Expected-Rejections":
        row["failed"] = (
            "" if result["status"] == "rejected" and result["http"] == 400 else "intake"
        )
        return row
    if result["status"] != "reported":
        row["failed"] = result.get("error", result["status"])
        return row
    folder = path.parent / name
    try:
        p = Package.model_validate_json((folder / "package.json").read_bytes())
        tests = checks(name, label, p)
    except (ValueError, KeyError, OSError, TypeError) as exc:
        row["failed"] = type(exc).__name__
        return row
    tests["artifacts"] = (
        all(
            (folder / f).is_file() and (folder / f).stat().st_size
            for f in ("report.html", "trace.json", "responses.json")
        )
        and not (folder / "decision.json").exists()
    )
    tests["masking"] = not result["leaks"]
    row.update(
        failed=", ".join(k for k, v in tests.items() if not v),
        report=Path(os.path.relpath(folder / "report.html", dest)).as_posix(),
        family=p.detection.failure_class,
        component=p.summary.where,
        confidence=p.summary.confidence.value,
        action=p.remediation.type,
        cause=p.summary.why,
        expected=label.get("cause", ""),
        notes=label.get("check", ""),
        gaps="; ".join(p.root_cause.missing_evidence),
        hits=p.usage.cache_hits,
        records=len(p.evidence),
        review=p.usage.inference,
        **{k: "pass" if v else "fail" for k, v in tests.items()},
    )
    return row


def main():
    parser = argparse.ArgumentParser(
        description="Later runs supersede earlier ones for matching cases."
    )
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    labels = json.loads((KIT / "Review/answers.json").read_bytes())
    labels.update(
        {
            f.stem: {"set": "Expected-Rejections"}
            for f in sorted((KIT / "Expected-Rejections").glob("*.zip"))
        }
    )
    rows = [review(k, v, args.runs, args.out) for k, v in labels.items()]
    data = io.StringIO(newline="")
    writer = csv.DictWriter(
        data,
        fieldnames=list(dict.fromkeys(k for r in rows for k in r)),
        lineterminator="\n",
    )
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                k: "'" + v
                if isinstance(v, str) and v.startswith(("=", "+", "-", "@"))
                else v
                for k, v in row.items()
            }
        )
    atomic(args.out / "results.csv", data.getvalue())
    summary = [
        "# LOCUS incident review",
        "",
        str(dict(Counter(r["status"] for r in rows))),
        "",
        (
            "Synthetic inputs; not a held-out human benchmark. Passing checks do not establish semantic correctness. "
            "Cause-term scoring applies only to labeled regression diagnoses. Other checks cover supplied labels and scenario invariants. "
            "Cache hits reuse matching recorded Ollama replies. Times include intake and rendering."
        ),
        "",
    ]
    for key in (
        "model",
        "pending",
        "artifacts",
        "masking",
        "clean_citations",
        "class",
        "first",
        "abstain",
        "remedy_type",
        "cause_score",
        "edges",
        "upstream",
        "evidence",
        "signal",
        "truncation",
    ):
        applicable = [r for r in rows if r.get(key) in ("pass", "fail")]
        if applicable:
            summary.append(
                f"- {key}: {sum(r.get(key) == 'pass' for r in applicable)}/{len(applicable)}"
            )
    summary += [
        "",
        f"Cases with missing outputs or failed checks: {sum(bool(r['failed']) for r in rows)}",
        "",
    ]
    print("\n".join(summary))
    summary += [
        "| Case | Group | Checks failed | Seconds | Cache hits |",
        "|---|---|---|---:|---:|",
    ]
    for r in rows:
        link = f"[{r['case']}]({r['report']})" if r.get("report") else r["case"]
        summary.append(
            f"| {link} | {r['set']} | {r['failed'] or '-'} | {r.get('elapsed', '-')} | {r.get('hits', '-')} |"
        )
    atomic(args.out / "REVIEW.md", "\n".join(summary) + "\n")


if __name__ == "__main__":
    main()
