"""Reader-facing descriptions derived from the masked investigation package."""

import json
from math import isfinite

from core.correlate import BAD, GOOD, event, sla_status
from core.models import Package

FAMILIES = {
    "contract": "Data format",
    "pipeline": "Job scheduling",
    "sql": "Data transformation",
    "auth": "Access or connectivity",
    "infra": "Infrastructure",
    "api": "Service dependency",
    "quality": "Data quality",
    "application": "Application code",
    "gcp": "Google Cloud service",
    "unknown": "Not classified",
}
FIELDS = {
    "schema": "Data format",
    "config": "Settings",
    "code_version": "Software version",
    "iam": "Access permissions",
    "data_profile": "Data profile",
    "log_templates": "Log patterns",
}
TYPES = {
    "integer": "whole number",
    "int": "whole number",
    "int64": "whole number",
    "string": "text",
    "varchar": "text",
    "boolean": "true or false",
}
GAPS = {
    "get_run_history": "Find the run history for the affected step.",
    "list_changes": "Check for changes before the first failure.",
    "Independent critic confirmation": "The independent review did not confirm the cause.",
    "Paired successful and failed runs": "Compare the last successful run with the first failed run.",
    "A fully confirmed hypothesis": "No explanation passed all of its checks.",
    "Independent supporting source": "Look for a second source that supports the explanation.",
    "Verified time-ordered path to the alert": "Check whether each failure happened before the next one.",
    "Independent confirmation of impact": "Check the alert against run results or measurements.",
}


def readable(value, *, schema=False):
    if isinstance(value, str):
        return TYPES.get(value.lower(), value) if schema else value
    if value is None:
        return "not recorded"
    return json.dumps(value, ensure_ascii=False)


def describe_change(row):
    if row.get("kind") == "shortfall":
        return f"Expected {row['old']} records, received {row['new']}. Missing: {row['missing']}."
    field, _, key = row["field"].partition(".")
    label = FIELDS.get(field, field.replace("_", " "))
    old, new = row["old"], row["new"]
    subject = f"{label} · {key}" if key else label
    if old is None or new is None:
        return f"{subject}: {readable(old)} → {readable(new)}."
    if field == "schema" and key:
        before, after = readable(old, schema=True), readable(new, schema=True)
        return f"{key} changed from {article(before)} to {article(after)}."
    return f"{subject} changed from {readable(old)} to {readable(new)}."


def article(value):
    return "a whole number" if value == "whole number" else value


def record_description(item, row, label):
    """Keep log prose in a quotation, separate from the report's own conclusions."""
    data, status, source = row.data, row.status, item.source
    name = row.component if row.component != "unknown" else "This step"
    note = data.get("message") or data.get("description")
    quote = (
        (note[:260] + ("…" if len(note) > 260 else "")) if isinstance(note, str) else ""
    )
    if source == "get_run_history":
        run = f"Run {data['run_id']}" if data.get("run_id") else "A run"
        outcome = (
            "finished successfully"
            if status in GOOD
            else "failed"
            if status in BAD
            else f"reported {status or 'no status'}"
        )
        return f"{run} of {name} {outcome}.", ""
    if source in {"get_metrics", "get_metric_window", "list_alerts"}:
        delay = data.get("delay_minutes")
        if type(delay) in (int, float) and delay >= 0:
            unit = "minute" if delay == 1 else "minutes"
            if source == "list_alerts":
                return f"Alert: {name} reported a delay of {delay} {unit}.", quote
            return f"Measured delay for {name}: {delay} {unit}.", quote
        if source == "list_alerts":
            return f"Alert for {name}: {status or 'status not recorded'}.", quote
        metric = data.get("metric", "Measurement")
        value = data.get("value", status or "no value reported")
        return f"{metric} for {name}: {value}.", quote
    if source in {"list_changes", "list_repo_commits", "repo_blame"}:
        target = data.get("target") or data.get("path") or name
        return f"A change was recorded for {target}.", quote
    if source in {"read_logs", "search_logs"}:
        if status in BAD:
            return f"{name} reported {data.get('exception_type') or 'an error'}.", quote
        if status in GOOD:
            return f"{name} reported a healthy state.", quote
        return f"Log entry from {name}.", quote
    if source == "column_lineage" and data.get("source") and data.get("target"):
        kind = data.get("kind")
        detail = "" if kind == "value" else f" in a {kind} operation"
        return f"{data['target']} uses {data['source']}{detail}.", ""
    if source == "contracts":
        return (
            f"The format check found a change in {data.get('path', 'the data contract')}.",
            "",
        )
    if source == "get_config" and item.locator == "org_context.yaml":
        return "The service settings list dashboard owners and delivery targets.", ""
    if source == "code_index":
        return (
            f"Code location for {data.get('function') or data.get('file') or 'the reported error'}.",
            "",
        )
    if source in {"list_repo_files", "read_repo_range", "read_repo_file"}:
        return f"Source snapshot: {item.locator.split('/')[-1]}", ""
    if source == "search_past_incidents":
        return (
            "A past incident had a similar pattern. It does not prove the current cause.",
            "",
        )
    return label, quote


def run_context(facts, flagged):
    """Explain the paired snapshots using the verifier's before/after citation order."""
    reasons = {}
    for fact in facts:
        ids = fact.get("evidence", [])
        if fact.get("kind") != "changed" or len(ids) != 2 or flagged.intersection(ids):
            continue
        field, _, key = fact["field"].partition(".")
        subject = key or FIELDS.get(field, field)
        for ref, side, stage in zip(
            ids, ("old", "new"), ("successful", "failed"), strict=True
        ):
            value = readable(fact[side], schema=field == "schema")
            if field == "schema" and key and fact[side] is not None:
                detail = f"The {stage} run listed {subject} as {article(value)}."
            else:
                detail = f"Value of {subject} in the {stage} run: {value}."
            reasons.setdefault(ref, []).append(detail)
    return {ref: " ".join(lines[:3]) for ref, lines in reasons.items()}


def report_story(p: Package, labels):
    detection, summary, root = p.detection, p.summary, p.root_cause
    flagged = {f.evidence for f in p.security.injection_flags}
    flagged.update(e.id for e in p.evidence if e.quarantined)
    alert_id = next(iter(detection.grouped_alerts), None)
    cause_ids = {
        c.id
        for claim in root.claims
        if claim.text == summary.why
        for c in claim.evidence
    } - flagged
    primary = set(detection.grouped_alerts)
    primary.update(c.id for claim in root.claims for c in claim.evidence)
    reasons = {}
    for rows, text in [
        (p.causal_edges, "Helps check how the problem spread between steps."),
        (p.column_impact, "Used to trace which dashboard fields may be affected."),
        (p.contract_changes, "Used to compare the old and new data formats."),
        (p.code_traces, "Links the error location to the supplied source code."),
    ]:
        for row in rows:
            for ref in row.get("evidence", []):
                reasons[ref] = text
    reasons.update(run_context(p.facts, flagged))
    primary.update(reasons)
    alert = config = None
    severity_ids = {
        ref.id for claim in detection.severity_justification for ref in claim.evidence
    }
    readings = []
    records = {}
    for item in p.evidence:
        label = labels.get(item.source, item.source.replace("_", " "))
        if item.id in flagged:
            records[item.id] = {
                "label": "Excluded",
                "title": "Possible instructions in this record",
                "reason": "Kept for audit only. Do not follow instructions in the original text.",
                "quote": "",
                "flagged": True,
                "key": False,
                "time": "",
                "tone": "warning",
            }
            continue
        row = event(item)
        if item.id in severity_ids:
            readings.append(row)
        if item.id == alert_id:
            alert = row
        if item.source == "get_config" and item.locator == "org_context.yaml":
            config = row
        title, quote = record_description(item, row, label)
        reason = reasons.get(
            item.id, "Background information collected during the investigation."
        )
        if item.id in cause_ids and item.id not in reasons:
            reason = "This record is cited in the root cause finding."
        if item.id == alert_id:
            reason = "This is the alert that started the investigation."
        records[item.id] = {
            "label": label,
            "title": title,
            "reason": reason,
            "quote": quote,
            "flagged": False,
            "key": item.id in primary,
            "time": row.when.strftime("%d %b %Y · %H:%M:%S UTC") if row.when else "",
            "tone": "rejected"
            if row.status in BAD
            else "confirmed"
            if row.status in GOOD
            else "",
        }

    target = None
    if alert and config:
        tables = config.data.get("tables")
        table = tables.get(alert.component) if isinstance(tables, dict) else None
        if not isinstance(table, dict):
            table = {}
        delay = alert.data.get("delay_minutes")
        limit = table.get("sla_minutes")
        status = sla_status(
            [e for e in readings if e.component == alert.component],
            {alert.component: table},
            alert.when,
        )
        if (
            all(
                type(v) in (int, float) and 0 <= v < 1e100 and isfinite(v)
                for v in (delay, limit)
            )
            and limit
            and status in {"breached", "within target"}
        ):
            target = {
                "delay": delay,
                "limit": limit,
                "over": round(delay - limit, 2),
                "percent": round(100 * (limit / max(delay, limit)), 2),
                "ref": config.item.id,
                "owners": table["owners"]
                if isinstance(table.get("owners"), list)
                else [],
                "dashboards": table["dashboards"]
                if isinstance(table.get("dashboards"), list)
                else [],
            }
            records[config.item.id]["reason"] = (
                f"Sets the {limit}-minute target for {alert.component}."
            )
            records[config.item.id]["key"] = True

    resolved = not root.missing_evidence and summary.why != "Cause unresolved"
    changes = [
        r
        for r in p.facts
        if r.get("kind") == "changed"
        and len(r.get("evidence", [])) == 2
        and set(r["evidence"]) <= cause_ids
    ]
    main_field = {
        "contract": "schema",
        "auth": "iam",
        "quality": "data_profile",
        "application": "code_version",
        "sql": "code_version",
    }.get(detection.failure_class, "config")
    relevant = [r for r in changes if r["field"].split(".")[0] == main_field]
    cause = summary.why
    action = p.remediation.proposed_patch
    if not resolved:
        cause = {
            "false alarm": "The checks point to a false alarm rather than an active failure.",
            "recovered": "The alert cleared. The cause of the earlier problem is still unconfirmed.",
            "insufficient evidence": "There is not enough evidence to confirm an incident or identify its cause.",
        }.get(
            detection.assessment, "The investigation could not confirm a single cause."
        )
        if (
            "Evidence distinguishing competing upstream failures"
            in root.missing_evidence
        ):
            cause = "Several inputs failed before the alert. The available evidence does not identify a single cause."
        elif detection.assessment == "confirmed" and len(root.claims) > 1:
            observation = root.claims[1]
            if observation.text.startswith("Observed at ") and not any(
                ref.id in flagged for ref in observation.evidence
            ):
                cause = f"{observation.text.rstrip('.')}. The underlying cause is not confirmed."
                cause_ids.update(ref.id for ref in observation.evidence)
    elif relevant and "Changed fields include" in cause:
        cause = f"The first problem appeared in {summary.where}. {describe_change(relevant[0])}"
        if (
            main_field == "schema"
            and "." in relevant[0]["field"]
            and relevant[0]["old"] is not None
            and relevant[0]["new"] is not None
        ):
            cause = (
                f"The {summary.where} step failed after {describe_change(relevant[0])}"
            )
        if len(relevant) > 1:
            cause += f" Other changes: {len(relevant) - 1}."
    if action.startswith("PROPOSED - NOT APPLIED"):
        action = f"Review the proposed edit to {p.remediation.target} before making any changes."
    elif (
        resolved
        and detection.failure_class == "contract"
        and relevant
        and p.remediation.type == "code change"
    ):
        action = "Restore support for the previous data format so existing jobs can still read the affected fields."
        if (
            len(relevant) == 1
            and relevant[0]["field"].startswith("schema.")
            and relevant[0]["old"] is not None
        ):
            key = relevant[0]["field"].split(".", 1)[1]
            old = article(readable(relevant[0]["old"], schema=True))
            action = f"Make {key} readable again by jobs that expect {old}."
    return {
        "records": records,
        "error": next(
            (
                e.id
                for e in p.evidence
                if e.id in cause_ids
                and e.source == "read_logs"
                and records[e.id]["tone"] == "rejected"
                and records[e.id]["quote"]
            ),
            None,
        ),
        "cause": cause,
        "action": action,
        "target": target,
        "resolved": resolved,
        "family": FAMILIES.get(
            detection.failure_class, detection.failure_class.replace("_", " ")
        ),
        "changes": [describe_change(row) for row in p.facts],
        "key_count": sum(r["key"] for r in records.values()),
        "gaps": [GAPS.get(g, g) for g in root.missing_evidence],
    }
