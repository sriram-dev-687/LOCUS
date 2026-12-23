"""Attach derived facts to the same ledger as their primary source records."""

import json
from collections import defaultdict

from .base import AdapterResult, invoke
from .column_lineage import trace
from .contracts import compare, diff


def scoped_context(org, affected, edges):
    """Keep only matching assets and fields reachable from affected components."""
    tables = {k: v for k, v in org.get("tables", {}).items() if k in affected}
    links = defaultdict(set)
    for edge in edges:
        links[edge["source"]].add(edge["target"])
    reachable = {field for field in links if field.rpartition(".")[0] in affected}
    pending = list(reachable)
    while pending:
        for target in links.get(pending.pop(), ()):
            if target not in reachable:
                reachable.add(target)
                pending.append(target)
    dashboards = {}
    for name, meta in org.get("dashboards", {}).items():
        fields = [
            f
            for f in meta.get("fields", [])
            if f.rpartition(".")[0] in affected or f in reachable
        ]
        if fields:
            dashboards[name] = {**meta, "fields": fields}
    return {"tables": tables, "dashboards": dashboards} if tables or dashboards else {}


def analyze(session, org):
    bundle = session.bundle
    c = session.c
    ledger = session.ledger
    assets = (
        {e.locator: e for e in session.read("list_repo_files")}
        if getattr(bundle, "assets", {})
        else {}
    )
    session.assets = assets
    reports = []
    changes = []
    schemas = {}

    def contract_analysis():
        pairs = {
            path.rsplit("/", 1)[0]
            for path in assets
            if path.startswith("contracts/")
            and path.endswith(("/before.yaml", "/after.yaml"))
        }
        for folder in sorted(pairs):
            before, after = [
                assets.get(folder + "/" + k + ".yaml") for k in ("before", "after")
            ]
            if not before or not after:
                return AdapterResult("partial", warnings=["Incomplete ODCS pair"])
            result = compare(
                before.excerpt,
                after.excerpt,
                min(
                    90,
                    max(
                        1, (session.cfg.wall_clock_seconds - session.budget.elapsed) / 2
                    ),
                ),
            )
            if result.status == "failed":
                return result
            schemas.update(result.data.get("schemas", {}))
            for row in result.data.get("changes", []):
                changes.append({**row, "evidence": [before.id, after.id]})
            if result.warnings:
                return result
        if not pairs and "schema" in c.diff:
            old, new = c.diff["schema"]
            if isinstance(old, dict) and isinstance(new, dict):
                table = c.node
                schemas[table] = {
                    k: v if isinstance(v, str) else "STRING" for k, v in new.items()
                }
                for change in diff(old, new, table):
                    changes.append(
                        {**change, "evidence": [c.good.item.id, c.bad.item.id]}
                    )
        return AdapterResult()

    flags = session.cfg.integrations
    _, meta = invoke(
        "contracts", "datacontract-cli", flags.get("contracts", True), contract_analysis
    )
    reports.append(meta)
    for i, change in enumerate(changes):
        entry = ledger.add("contracts", f"contract-diff#{i}", json.dumps(change))
        change["evidence"].append(entry.id)
        meta["evidence"].append(entry.id)
    c.contracts = changes
    c.derived = ledger.items
    for path, entry in assets.items():
        if path.startswith("config/") and path.endswith("schemas.json"):
            try:
                schemas.update(json.loads(entry.excerpt))
            except (ValueError, TypeError):
                session.failures.add("Invalid table schemas")
    ol = getattr(bundle, "ol", AdapterResult())
    ol_meta = getattr(bundle, "ol_meta", None)
    if ol_meta:
        reports.append(ol_meta)
    sql = {loc: e.excerpt for loc, e in assets.items() if loc.lower().endswith(".sql")}
    result, meta = invoke(
        "sqlglot",
        "sqlglot",
        flags.get("sqlglot", True),
        trace,
        sql,
        schemas,
        [c["path"] for c in changes],
        org.get("dashboards", {}),
        ol.data.get("edges", []),
    )
    reports.append(meta)
    edges = result.data.get("edges", [])
    for edge in edges:
        record = ledger.add("column_lineage", edge["locator"], json.dumps(edge))
        edge["evidence"] = [record.id]
        meta["evidence"].append(record.id)
        if edge["origin"] == "openlineage" and ol_meta:
            ol_meta["evidence"].append(record.id)
    scoped = scoped_context(org, {session.origin, *session.radius.downstream}, edges)
    if scoped:
        entry = ledger.add("get_config", "org_context.yaml", json.dumps(scoped))
        if not entry.quarantined:
            c.org_entry = entry
            c.org = json.loads(entry.excerpt)
    allowed = {
        (name, field)
        for name, meta in c.org.get("dashboards", {}).items()
        for field in meta.get("fields", [])
    }
    impacts = [
        row
        for row in result.data.get("impact", [])
        if (row["dashboard"], row["field"]) in allowed
    ]
    for impact in impacts:
        chain = set(zip(impact["path"], impact["path"][1:], strict=False))
        impact["evidence"] = [
            i
            for edge in edges
            if (edge["source"], edge["target"]) in chain
            for i in edge["evidence"]
        ]
        impact["evidence"].extend(
            i for ch in changes if ch["path"] in impact["path"] for i in ch["evidence"]
        )
    from .code_index import index

    code, meta = invoke(
        "code_index",
        "tree-sitter",
        flags.get("code_index", True),
        index,
        assets,
        getattr(c, "all_events", c.events),
        ledger,
    )
    reports.append(meta)
    c.code = code.data.get("hits", [])
    for m in reports:
        # Unknown downstream columns do not refute an independently proven local failure.
        if m["name"] == "sqlglot" and m["status"] == "partial":
            continue
        if (
            m["name"] == "code_index"
            and m["status"] == "partial"
            and any(
                h.get("patch")
                and any(change.item.id in h["evidence"] for change in c.changes)
                and any(
                    log.source == "read_logs" and log.item.id in h["evidence"]
                    for log in c.local
                )
                for h in c.code
            )
        ):
            continue
        if m["status"] != "ok" and m["warnings"] != ["Disabled by configuration"]:
            session.failures.update(m["warnings"])
    session.analysis = {
        "contract_changes": changes,
        "column_impact": impacts,
        "column_edges": edges,
        "code_traces": c.code,
        "integrations": reports,
    }
