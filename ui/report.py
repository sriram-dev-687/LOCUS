"""Self-contained reports and shared presentation helpers for the local UI."""

import json
from hashlib import sha256
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markdown import Markdown

from core.correlate import BAD, FIELDS, GOOD, event
from core.models import Package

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
    "list_alerts": "Alert triggers",
    "get_metrics": "Point metrics",
    "get_metric_window": "12h metric window",
    "get_run_history": "Run history",
    "list_changes": "Change records",
    "read_logs": "Log streams",
    "search_logs": "Targeted log search",
    "list_repo_files": "Repository & asset inventory",
    "read_repo_file": "Repository file reads",
    "read_repo_range": "Repository line excerpts",
    "repo_blame": "Repository line blame",
    "list_repo_commits": "Repository commits",
    "search_past_incidents": "Past incident memory",
    "get_config": "Config context",
    "contracts": "Contract schema diff",
    "column_lineage": "SQL column lineage",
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
            t for t, status in row.get("sources", {}).items() if status == "no data"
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


def render(path: Path, *, live: bool = False, package: Package | None = None) -> str:
    """Build the report from the package, with decision controls on the live page."""
    p = (
        package
        if package is not None
        else Package.model_validate_json(path.read_bytes())
    )
    return TEMPLATES.get_template("report.html").render(
        symptom=alert_description(p),
        diff=comparison(p),
        checks=agent_checks(p),
        p=p,
        revision=sha256(p.model_dump_json().encode()).hexdigest(),
        live=live,
        decision=decision_label(path.with_name("decision.json")) if live else "",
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
