"""Independent checks of temporal and typed facts before model review."""

import networkx as nx

from .correlate import BAD, GOOD, lineage


def analyze(c):
    facts = []
    if c.good and c.bad:
        for field, (old, new) in c.diff.items():
            if field == "log_templates" or old == new:
                continue
            pairs = {field: (old, new)}
            if isinstance(old, dict) and isinstance(new, dict):
                pairs = {
                    field + "." + k: (old.get(k), new.get(k))
                    for k in sorted(old.keys() | new.keys())
                    if old.get(k) != new.get(k)
                }
            for k, (a, b) in pairs.items():
                facts.append(
                    {
                        "kind": "changed",
                        "field": k,
                        "old": a,
                        "new": b,
                        "evidence": [c.good.item.id, c.bad.item.id],
                    }
                )
    graph = c.graph
    scope = {
        c.node,
        *c.radius.downstream,
        *c.radius.upstream,
        *nx.ancestors(graph, c.seed.component),
    }
    coverage = []
    reasons = []
    by_node = {}
    for e in c.events:
        by_node.setdefault(e.component, []).append(e)
    for node in sorted(scope):
        events = by_node.get(node, [])
        state = "checked" if events else "no data"
        reason = "Observations checked"
        if node in c.radius.upstream:
            if any(
                e.status in BAD and e.when and c.first.when and e.when <= c.first.when
                for e in events
            ):
                reason = "Earlier upstream error remains possible"
                reasons.append(reason + " at " + node)
            elif any(e.status in GOOD for e in events):
                reason = "Healthy observations recorded"
            elif not events:
                reason = "No upstream observation supplied"
            else:
                reason = "No earlier failure recorded"
        coverage.append(
            {
                "component": node,
                "status": state,
                "reason": reason,
                "sources": {
                    tool: (
                        "checked"
                        if any(e.source == tool for e in events)
                        else "no data"
                    )
                    for tool in [
                        "list_alerts",
                        "get_run_history",
                        "get_metrics",
                        "list_changes",
                        "read_logs",
                        "list_repo_commits",
                    ]
                },
                "evidence": [e.item.id for e in events[:6]],
            }
        )
    causal = []
    for a, b in sorted(graph.subgraph(scope).edges):
        before = next(
            (e for e in by_node.get(a, []) if e.when and e.status in BAD), None
        )
        after = next(
            (e for e in by_node.get(b, []) if e.when and e.status in BAD), None
        )
        link = next(
            (
                e
                for e in by_node.get(b, [])
                if (not e.when or not c.seed.when or e.when <= c.seed.when)
                and (
                    (
                        isinstance(e.data.get("upstream"), list)
                        and a in e.data["upstream"]
                    )
                    or (e.data.get("sql") and lineage([e]).has_edge(a, b))
                )
            ),
            None,
        )
        proven = bool(
            link
            and before
            and after
            and before.when <= after.when
            and c.seed.when
            and after.when <= c.seed.when
        )
        causal.append(
            {
                "source": a,
                "target": b,
                "proven": proven,
                "reason": "Dependency and ordered anomalies"
                if proven
                else "Missing dependency or ordered observations",
                "evidence": list(
                    dict.fromkeys(e.item.id for e in (link, before, after) if e)
                ),
            }
        )
    path = nx.DiGraph([(e["source"], e["target"]) for e in causal if e["proven"]])
    path.add_nodes_from([c.node, c.seed.component])
    if c.node != c.seed.component and not nx.has_path(path, c.node, c.seed.component):
        reasons.append("Verified time-ordered path to the alert")
    # SQL name resolution precedes reading input rows. A missing grandparent
    # cannot explain a compiler rejection when the direct inputs checked out.
    parents = set(graph.predecessors(c.node))
    compile_error = (
        bool(parents)
        and c.bad
        and c.seed.when
        and any(
            e.source == "read_logs"
            and e.status in BAD
            and e.when
            and c.bad.when <= e.when <= c.seed.when
            and isinstance(e.data.get("sql"), str)
            and "SQLSTATE 42702" in str(e.data.get("message", ""))
            and "ambiguous" in str(e.data.get("message", "")).casefold()
            for e in c.local
        )
        and all(
            any(
                e.status in GOOD and e.when and e.when <= c.bad.when
                for e in by_node.get(parent, [])
            )
            for parent in parents
        )
    )
    for row in coverage:
        if (
            not compile_error
            and row["status"] != "checked"
            and row["component"] in c.radius.upstream
        ):
            reasons.append("Upstream coverage at " + row["component"])
    return {"facts": facts, "causal_edges": causal, "coverage": coverage}, reasons


def families(items):
    categories = {
        "read_logs": "logs",
        "get_run_history": "history",
        "list_changes": "config",
        "list_repo_commits": "code",
        "read_repo_file": "code",
        "get_metrics": "metrics",
        "search_past_incidents": "history",
        "get_config": "config",
        "list_repo_files": "code",
    }
    return {categories[e.source] for e in items if e.source in categories}
