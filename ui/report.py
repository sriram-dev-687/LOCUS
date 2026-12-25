"""Self-contained reports and shared presentation helpers for the local UI."""

import json
from hashlib import sha256
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markdown import Markdown

from core.correlate import BAD, FIELDS, GOOD, event
from core.models import Package

from .explanations import report_story

TEMPLATES = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=True,
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)
CHOICES = {
    "approve": "Approved",
    "reject": "Rejected",
    "request_more_investigation": "More investigation requested",
}


def decision_label(path: Path) -> str:
    """Read a separate human record without modifying the review snapshot."""
    if not path.exists():
        return ""
    try:
        return CHOICES[json.loads(path.read_bytes())["choice"]]
    except (ValueError, OSError, KeyError, TypeError):
        return "Check decision file"


def comparison(package: Package):
    """Compare only a unique successful/failed pair cited by the leading hypothesis."""
    if not package.investigation.hypotheses:
        return None
    ids = {r.id for r in package.investigation.hypotheses[0].evidence}
    rows = [
        event(e)
        for e in package.evidence
        if e.source == "get_run_history" and e.id in ids
    ]
    rows = [e for e in rows if e.component == package.summary.where and e.when]
    if len(rows) != 2:
        return None
    before, after = sorted(rows, key=lambda e: e.when)
    if (
        before.status not in GOOD
        or after.status not in BAD
        or before.when >= after.when
    ):
        return None
    changes = []

    def show(name, old, new):
        if old != new:
            changes.append(
                (
                    name,
                    json.dumps(old, ensure_ascii=False),
                    json.dumps(new, ensure_ascii=False),
                )
            )

    for field in FIELDS:
        old, new = before.data.get(field), after.data.get(field)
        if old is None or new is None:
            continue
        if isinstance(old, dict) and isinstance(new, dict):
            for key in sorted(old.keys() | new.keys()):
                if key in old and key in new:
                    show(f"{field}.{key}", old[key], new[key])
                else:
                    changes.append(
                        (
                            f"{field}.{key}",
                            json.dumps(old[key]) if key in old else "Absent",
                            json.dumps(new[key]) if key in new else "Absent",
                        )
                    )
        else:
            show(field, old, new)
    return {"before": before.item.id, "after": after.item.id, "changes": changes}


def alert_description(package: Package) -> str:
    """Surface measured delay when the first grouped alert supplies one."""
    ids = package.detection.grouped_alerts
    flagged = {f.evidence for f in package.security.injection_flags}
    if ids and ids[0] not in flagged:
        match = next((item for item in package.evidence if item.id == ids[0]), None)
        if match is not None:
            alert = event(match)
            delay = alert.data.get("delay_minutes")
            if (
                type(delay) in (int, float)
                and delay > 0
                and alert.component != "unknown"
            ):
                unit = "minute" if delay == 1 else "minutes"
                return f"{alert.component} reported a delay of {delay} {unit}."
    return package.summary.what_broke


TOOL_LABELS = {
    "list_alerts": "Alert",
    "get_metrics": "Measurements",
    "get_metric_window": "Metric history",
    "get_run_history": "Run history",
    "list_changes": "Change history",
    "read_logs": "Service log",
    "search_logs": "Log search",
    "list_repo_files": "Source files",
    "read_repo_file": "Repository file reads",
    "read_repo_range": "Repository line excerpts",
    "repo_blame": "Repository line blame",
    "list_repo_commits": "Repository commits",
    "search_past_incidents": "Past incident memory",
    "get_config": "Service settings",
    "contracts": "Data format check",
    "column_lineage": "Field dependency",
    "code_index": "Code syntax trace",
}
DEEP_CHECKS = (
    ("get_metric_window", "Query 12h metric history leading up to the alert"),
    (
        "search_logs",
        "Search logs specifically for affected components and changed fields",
    ),
    (
        "list_repo_files",
        "Inventory all repository, config, and contract snapshots in the bundle",
    ),
    (
        "read_repo_range",
        "Inspect line ranges of repository SQL, Python, or Java files",
    ),
    ("repo_blame", "Trace commit authorship and line ranges on repository files"),
    ("list_repo_commits", "Inspect repository commit history for recent changes"),
)


def agent_checks(package: Package) -> dict:
    """Summarize completed read-only checks and remaining actions the agent can run."""
    counts: dict[str, int] = {}
    for item in package.evidence:
        counts[item.source] = counts.get(item.source, 0) + 1
    completed = [
        {"tool": name, "label": TOOL_LABELS.get(name, name), "records": count}
        for name, count in sorted(counts.items())
    ]
    ran_deep = set(counts)
    for note in package.investigation.loops:
        if "ran " in note:
            ran_deep.update(
                part.strip() for part in note.split("ran ", 1)[1].split(",")
            )
    available = [
        {"tool": tool, "detail": detail}
        for tool, detail in DEEP_CHECKS
        if tool not in ran_deep
    ]
    for row in package.column_impact:
        if row.get("state") == "unknown":
            available.append(
                {
                    "tool": "column_lineage",
                    "detail": f"Column trace for {row.get('field', 'unknown')} is incomplete (requires SQL/OpenLineage mapping)",
                }
            )
    for row in package.coverage:
        missing_tools = [
            TOOL_LABELS.get(t, t)
            for t, status in row.get("sources", {}).items()
            if status == "no data"
        ]
        if missing_tools:
            available.append(
                {
                    "tool": row.get("component", "component"),
                    "detail": f"No data returned for {', '.join(missing_tools)}",
                }
            )
    for gap in package.root_cause.missing_evidence:
        available.append({"tool": "gap", "detail": f"Resolve gap: {gap}"})
    return {"completed": completed, "available": available}


def previous_diagnosis(history: list[dict], revision: str) -> dict | None:
    """Only a deeper pass records a prior diagnosis; a request alone is not one."""
    previous = next(
        (
            row
            for row in reversed(history)
            if row.get("revision") and row["revision"] != revision
        ),
        None,
    )
    if not previous or previous.get("choice") != "request_more_investigation":
        return None
    summary = previous.get("summary")
    if isinstance(summary, str):
        _, _, diagnosis = summary.partition("Prior diagnosis: ")
        if diagnosis.strip():
            return {"revision": previous["revision"], "diagnosis": diagnosis.strip()}
    return None


def render(
    path: Path,
    *,
    live: bool = False,
    package: Package | None = None,
    history: list[dict] | None = None,
) -> str:
    """Build the report from the package, with decision controls on the live page."""
    from core.approval import build_approval

    p = (
        package
        if package is not None
        else Package.model_validate_json(path.read_bytes())
    )
    approval = build_approval(p)
    revision = sha256(p.model_dump_json().encode()).hexdigest()
    history = sorted(history or [], key=lambda row: str(row.get("at") or ""))
    decision = decision_label(path.with_name("decision.json")) if live else ""
    story = report_story(p, TOOL_LABELS)
    alert = story["records"].get(next(iter(p.detection.grouped_alerts), None))
    paged = len(p.evidence) > 500
    timeline = p.investigation.timeline
    if len(timeline) > 500:
        timeline = [
            row
            for i, row in enumerate(timeline)
            if i in (0, len(timeline) - 1)
            or story["records"][row["evidence"]]["key"]
            or row["event"] in BAD
        ][:500]
    return TEMPLATES.get_template("report.html").render(
        timeline=timeline,
        archive=[
            {
                **story["records"][e.id],
                "id": e.id,
                "source": e.source,
                "locator": e.locator,
                "raw": e.excerpt,
                "hash": e.hash,
                "retrieved": e.retrieved_at.isoformat(),
            }
            for e in p.evidence
        ]
        if paged
        else [],
        symptom=alert_description(p)
        if alert and not alert["flagged"]
        else "No trusted alert to display.",
        story=story,
        tools=TOOL_LABELS,
        diff=comparison(p),
        checks=agent_checks(p),
        p=p,
        approval=approval,
        revision=revision,
        history=history,
        previous=previous_diagnosis(history, revision),
        choice_labels=CHOICES,
        live=live,
        decision=decision,
        follow_up=decision == CHOICES["request_more_investigation"],
        evidence_numbers={e.id: f"{n:02d}" for n, e in enumerate(p.evidence, 1)},
    )


def framework_page(source: Path) -> str:
    """Build a printable guide only from repository-owned Markdown."""
    parser = Markdown(
        extensions=["tables", "fenced_code", "toc"],
        extension_configs={"toc": {"toc_depth": "2-2"}},
    )
    body = parser.convert(source.read_text(encoding="utf8"))
    return TEMPLATES.get_template("framework.html").render(body=body, toc=parser.toc)
