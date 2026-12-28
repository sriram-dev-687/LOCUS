"""Grade finished isolated runs. This command never starts an investigation."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from core.approval import build_approval
from core.export import export_report, responses_digest
from core.models import Package

from .blind_score import grade

METRICS = {
    "class": "Failure family",
    "first": "First affected component",
    "cause": "Cause terms + family + component",
    "abstention": "Decision to attribute or abstain",
    "remedy": "Remedy type",
}


def audit_approval(case, package, data, sheet=None):
    """Check the handoff against the actual read trace and model response."""
    if sheet is None:
        sheet = json.loads((case / "approval.json").read_bytes())
        if not (case / "approval.html").is_file():
            raise ValueError(f"{case.name}: missing printable approval")
    if sheet != build_approval(package):
        raise ValueError(f"{case.name}: missing or stale approval sheet")
    if (
        sheet["applied"] is not False
        or sheet["decision"] is not None
        or (
            sheet["validation_status"] != "not_performed"
            or sheet["status"] != "AWAITING_HUMAN_DECISION"
            or not all(
                sheet[k]
                for k in ("risks", "rollback", "validation", "target", "impact")
            )
        )
    ):
        raise ValueError(f"{case.name}: invalid review boundary")
    steps = data["trace"]["steps"]
    reads = {eid for s in steps if s["step"] == "read" for eid in s["evidence"]}
    sources = {r["id"] for r in sheet["records"] if not r["quarantined"]}
    if not set(sheet["evidence"]) <= sources or not sources.intersection(reads):
        raise ValueError(f"{case.name}: missing retrieved evidence")
    review = package.remediation.review
    if review and review.reference:
        matches = [s for s in steps if s.get("role") == "review_plan"]
        replies = [
            r["answer"]
            for r in data["responses"].values()
            if r["role"] == "review_plan"
        ]
        if (
            len(matches) != 1
            or len(replies) != 1
            or review.verdict != matches[0]["choice"]
            or review.verdict != replies[0]["choice"]
            or review.reference != matches[0]["reference"]
            or review.reference != replies[0]["reference"]
            or review.reference not in matches[0]["evidence"]
        ):
            raise ValueError(f"{case.name}: unsupported plan review")
    if sheet["action"] != package.remediation.type:
        raise ValueError(f"{case.name}: change withheld inconsistently")
    return sheet["readiness"]


def recording(data, sheet):
    """Compact a checked run without duplicating its package inside the trace."""
    trace = data["trace"]
    package = data["package"]
    if trace.get("snapshot") != package:
        raise ValueError("Snapshot mismatch")
    return {
        "trace": trace,
        "responses": data["responses"],
        "approval": sheet,
    }


def read_recording(path):
    archived = json.loads(path.read_bytes())
    trace, replies = archived["trace"], archived["responses"]
    package = trace["snapshot"]
    body = json.dumps(package, ensure_ascii=False, indent=2)
    if (
        trace["digest"] != sha256(body.encode()).hexdigest()
        or trace.get("responses_digest") != responses_digest(replies)
        or package.get("schema_version") != "1.2"
    ):
        raise ValueError(f"{path.name}: inconsistent recording")
    return {"package": package, "trace": trace, "responses": replies}, archived[
        "approval"
    ]


def audit(folder: Path) -> dict:
    """Validate the labeled cohort, ignoring unrelated local investigations."""
    labels = json.loads(Path(__file__).with_name("blind_truth.json").read_bytes())
    rows = []
    totals = Counter()
    models = set()
    handoffs = Counter()
    families = Counter()
    for name, expected in sorted(labels.items()):
        case = folder / name
        archive = folder / f"{name}.json"
        sheet = None
        if archive.is_file():
            if case.exists():
                raise ValueError(f"{name}: ambiguous results")
            data, sheet = read_recording(archive)
        else:
            data = json.loads(export_report(case))
        p = Package.model_validate(data["package"])
        steps = data["trace"]["steps"]
        if (
            p.incident_id != name
            or not steps[0].get("isolated")
            or p.usage.inference != "completed"
            or p.usage.cache_hits
            or not data["responses"]
            or not data["trace"].get("responses_digest")
            or p.investigation.similar_past_incidents
            or any(s.get("tool") == "search_past_incidents" for s in steps)
            or p.remediation.applied
            or p.decision.state != "pending"
            or (case / "decision.json").exists()
            or (
                sheet is None
                and data != json.loads((case / "report.json").read_bytes())
            )
        ):
            raise ValueError(
                f"{name}: expected a complete, isolated, pending investigation"
            )
        models.add((p.usage.model_version, p.usage.digest))
        readiness = None
        if p.schema_version == "1.2":
            readiness = audit_approval(case, p, data, sheet)
            handoffs[readiness] += 1
        totals.update(
            input=p.usage.tokens_in,
            output=p.usage.tokens_out,
            tools=p.usage.tool_calls,
            replies=len(data["responses"]),
        )
        result = grade(p, expected)
        families[expected["class"]] += 1
        rows.append(
            {
                "incident_id": name,
                "expected": expected["class"],
                "reported": p.detection.failure_class,
                "checks": {key: result[key] for key in METRICS},
                "report": archive.name if sheet is not None else f"{name}/report.json",
                "readiness": readiness,
                "status": p.status,
                "applied": p.remediation.applied,
                "support": p.summary.confidence.value,
                "package_digest": data["trace"]["digest"],
            }
        )
    if len(models) != 1:
        raise ValueError("Expected one model and digest for the cohort")
    if handoffs and handoffs.total() != len(rows):
        raise ValueError("Do not mix current and legacy packages")
    model, digest = models.pop()
    metrics = {}
    for key in METRICS:
        values = [row["checks"][key] for row in rows]
        metrics[key] = {
            "matched": values.count(True),
            "applicable": len(values) - values.count(None),
        }
    return {
        "cohort": "Known synthetic regression cases, not a held-out benchmark",
        "families": dict(sorted(families.items())),
        "model": model,
        "digest": digest,
        "usage": dict(totals),
        "metrics": metrics,
        "handoffs": dict(handoffs),
        "cases": rows,
    }


def score(folder: Path) -> str:
    report = audit(folder)
    rows = report["cases"]
    handoffs = Counter(report["handoffs"])
    totals = report["usage"]
    compact = all("/" not in row["report"] for row in rows)
    grader = (
        "[grader](../../blind_score.py)" if compact else "grader (eval/blind_score.py)"
    )
    lines = [
        "# Isolated incident regression",
        "",
        (
            f"{len(rows)} known synthetic cases across {len(report['families'])} families. "
            "One run per case, no response cache, no history reads, no human decisions or applied changes."
        ),
        f"Model: `{report['model']}` (`{report['digest']}`).",
        "",
        (
            f"Usage: {totals['input']:,} input tokens, {totals['output']:,} output tokens, "
            f"{totals['tools']} read calls and {totals['replies']} recorded replies."
        ),
        "",
        "| Check | Matched / applicable |",
        "| --- | ---: |",
    ]
    for key, label in METRICS.items():
        metric = report["metrics"][key]
        lines.append(f"| {label} | {metric['matched']}/{metric['applicable']} |")
    lines += [
        "",
        (
            f"The {grader} checks reference terms, not semantic correctness. "
            "Cause excludes expected abstentions. A matching remedy type does not validate the fix. "
            "These cases informed development and are not a held-out benchmark."
        ),
        "",
        "| Case | Expected | Reported | Unmatched checks |",
        "| --- | --- | --- | --- |",
    ]
    for row in rows:
        missed = ", ".join(k for k, v in row["checks"].items() if v is False)
        path = ("cases/" if compact else "") + row["report"]
        lines.append(
            f"| [{row['incident_id']}]({path}) | {row['expected']} | {row['reported']} | {missed or '-'} |"
        )
    if handoffs:
        lines += [
            "",
            "## Approval audit",
            "",
            (
                f"{len(rows)} matching approval exports, with linked observations and pending human review. "
                f"{handoffs['conditional']} conditional proposals, {handoffs['observe']} monitoring plans, "
                f"{handoffs['evidence_required']} evidence requests."
            ),
            "",
            (
                "The audit checks that the saved handoff matches the investigation and that a cited model "
                "review matches its trace and recorded response. It does not execute a change, measure "
                "recovery or certify that a recommendation is correct."
            ),
        ]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--json", action="store_true", help="Print the audit as JSON")
    args = parser.parse_args()
    print(json.dumps(audit(args.folder), indent=2) if args.json else score(args.folder))
