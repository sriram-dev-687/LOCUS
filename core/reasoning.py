"""Independent checks of temporal and typed facts before model review."""

import re

import networkx as nx

from .correlate import BAD, GOOD, lineage, work_scope


def _current(events, cutoff, snapshot):
    """Exclude future, superseded and explicitly unrelated observations."""
    rows = [
        e
        for e in events
        if (not cutoff or not e.when or e.when <= cutoff)
        and (not snapshot or e.data.get("snapshot", snapshot) == snapshot)
    ]
    last_good = {
        work_scope(e): e.when
        for e in rows
        if e.when and e.source == "get_run_history" and e.status in GOOD
    }
    return [
        e
        for e in rows
        if work_scope(e) not in last_good
        or (e.when and e.when >= last_good[work_scope(e)])
    ]


def _dependency(a, b, upstream, downstream, cutoff):
    before = next((e for e in upstream if e.when and e.status in BAD), None)
    after = next((e for e in downstream if e.when and e.status in BAD), None)
    link = next(
        (
            e
            for e in reversed(downstream)
            if (isinstance(e.data.get("upstream"), list) and a in e.data["upstream"])
            or (e.data.get("sql") and lineage([e]).has_edge(a, b))
        ),
        None,
    )
    proof = [link, before, after]
    if not link:
        return False, "No dependency record for this incident window.", proof
    if not before:
        healthy = next((e for e in reversed(upstream) if e.status in GOOD), None)
        if healthy:
            proof.append(healthy)
            return (
                False,
                f"{a} reported success. The dependency is recorded, but no upstream failure is established.",
                proof,
            )
        return (
            False,
            f"The dependency is recorded, but no dated failure at {a} was established.",
            proof,
        )
    if not after:
        return (
            False,
            f"The dependency is recorded, but no matching failure at {b} was established.",
            proof,
        )
    snapshots = {str(e.data["snapshot"]) for e in proof if e.data.get("snapshot")}
    if len(snapshots) > 1 or any(
        link.data.get(key) and link.data[key] != before.data.get("run_id")
        for key in ("upstream_run_id", "parent_run_id")
    ):
        return (
            False,
            "The dependency records refer to different snapshots or runs.",
            proof,
        )
    if not cutoff or not link.when or before.when > after.when:
        return (
            False,
            "The observed order does not establish that the upstream failure led to the downstream one.",
            proof,
        )
    return True, "Dependency and ordered anomalies", proof


def analyze(c, balance=None):
    facts = []
    if balance:
        facts.append(
            {
                "kind": "shortfall",
                "field": "row_count",
                "old": balance.expected,
                "new": balance.actual,
                "missing": balance.expected - balance.actual,
                "evidence": [e.item.id for e in balance.records],
            }
        )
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
    snapshot = (c.bad or c.seed).data.get("snapshot")
    current = {
        node: _current(rows, c.seed.when, snapshot) for node, rows in by_node.items()
    }
    for node in sorted(scope):
        events = by_node.get(node, [])
        state = "checked" if events else "no data"
        reason = "Observations checked"
        if node in c.radius.upstream:
            if any(
                e.status in BAD and e.when and c.first.when and e.when <= c.first.when
                for e in current.get(node, ())
            ):
                reason = "Earlier upstream error remains possible"
                reasons.append(reason + " at " + node)
            elif balance and node == balance.writer.component:
                reason = balance.summary
            elif balance and node == balance.source.component:
                reason = f"Source reported {balance.expected} records for {snapshot}, matching the expected count."
            elif any(e.status in GOOD for e in current.get(node, ())):
                reason = "Successful execution recorded; output correctness is a separate check"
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
                "evidence": [e.item.id for e in (current.get(node) or events)[-6:]],
            }
        )
    causal = []
    for a, b in sorted(graph.subgraph(scope).edges):
        proven, reason, proof = _dependency(
            a, b, current.get(a, []), current.get(b, []), c.seed.when
        )
        if balance and (a, b) == (balance.source.component, balance.writer.component):
            proof = [balance.source, balance.writer]
            proven = False
            reason = (
                f"{b} depends on {a}. For {snapshot}, {a} reported {balance.expected} "
                f"records and {b} wrote {balance.actual}. The counts do not establish a failure at {a}."
            )
        elif balance and (a, b) == (balance.writer.component, balance.audit.component):
            proof = balance.records
            reason = balance.summary
            proven = True
        elif not proven and c.bad and a == c.bad.component and c.seed.when:
            held = _held_by(c.bad, by_node.get(b, []), c.seed.when)
            if held:
                proof = [c.bad, *held]
                proven = True
                reason = f"{b} was blocked by {c.bad.data['run_id']} at {a}."
        causal.append(
            {
                "source": a,
                "target": b,
                "proven": proven,
                "reason": reason,
                "evidence": list(dict.fromkeys(e.item.id for e in proof if e)),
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


def _held_by(failure, events, cutoff):
    """Blocked is not an error in itself. Require a named, ordered gate."""
    run = failure.data.get("run_id")
    snapshot = failure.data.get("snapshot")
    if (
        not snapshot
        or not isinstance(run, str)
        or not re.fullmatch(r"[\w.:-]{1,96}", run)
    ):
        return None
    records = [e for e in events if e.when and failure.when <= e.when <= cutoff]
    blocks = {
        e.data["run_id"]: e
        for e in records
        if e.source == "get_run_history"
        and e.status == "blocked"
        and e.data.get("snapshot") == snapshot
        and e.data.get("upstream") == [failure.component]
        and isinstance(e.data.get("run_id"), str)
        and e.data["run_id"]
    }
    for e in records:
        if e.source != "read_logs" or not isinstance(e.data.get("run_id"), str):
            continue
        block = blocks.get(e.data["run_id"])
        if block and re.search(
            rf"\b(?:held|blocked) by {re.escape(run)}(?=[.,;]?(?:\s|$))",
            str(e.data.get("message", "")),
            re.IGNORECASE,
        ):
            return block, e
    return None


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
