"""Column lineage for static BigQuery SELECTs."""

from pathlib import Path

import networkx as nx
import sqlglot
from sqlglot import exp
from sqlglot.lineage import lineage
from sqlglot.optimizer.qualify import qualify

from .base import AdapterResult


def trace(models, schemas, changed, dashboards, observed=()):
    graph = nx.DiGraph()
    edges = list(observed)
    uncertain = set()
    warnings = []
    known = set()
    schemas = {t: dict(fields) for t, fields in schemas.items()}
    jobs = []
    deps = nx.DiGraph()
    for path, text in models.items():
        table = Path(path).stem
        try:
            if any(
                token in text.lower()
                for token in ("execute immediate", "{{", "$" + "{", "{%")
            ):
                raise ValueError()
            q = sqlglot.parse_one(text, read="bigquery")
            if isinstance(q, (exp.Create, exp.Insert)):
                table = q.this.name
                q = q.expression
            if not isinstance(q, exp.Query) or not table:
                raise ValueError()
            jobs.append((table, path, q, text))
            deps.add_node(table)
            deps.add_edges_from(
                (t.name, table) for t in q.find_all(exp.Table) if t.name != table
            )
        except (sqlglot.errors.SqlglotError, ValueError, AttributeError):
            uncertain.add(table)
            warnings.append("Unresolved SQL in " + path)
    order = (
        list(nx.topological_sort(deps)) if nx.is_directed_acyclic_graph(deps) else []
    )
    for table, path, q, text in sorted(
        jobs, key=lambda j: order.index(j[0]) if order else 0
    ):
        try:
            ctes = {c.alias for c in q.find_all(exp.CTE)}
            names = {
                t.alias_or_name: t.name
                for t in q.find_all(exp.Table)
                if t.name not in ctes
            }
            if not order or any(not schemas.get(t) for t in names.values()):
                uncertain.add(table)
            qualified = qualify(
                q.copy(),
                dialect="bigquery",
                schema=schemas,
                identify=False,
                validate_qualify_columns=False,
            )
            outputs = qualified.named_selects
            if not outputs or "*" in outputs or len(set(outputs)) != len(outputs):
                raise ValueError()
            schemas[table] = {k: "UNKNOWN" for k in outputs}
            for field in outputs:
                target = f"{table}.{field}"
                known.add(target)
                node = lineage(field, qualified, schema=schemas, dialect="bigquery")
                used = set()
                for n in node.walk():
                    if n.downstream:
                        continue
                    if isinstance(n.expression, exp.Table):
                        used.add(
                            (n.expression.name, n.name.rsplit(".", 1)[-1], "value")
                        )
                    elif n.expression.find(exp.Column) or isinstance(
                        n.expression, exp.Placeholder
                    ):
                        uncertain.add(table)
                for clause in qualified.find_all(
                    exp.Join, exp.Where, exp.Group, exp.Window, exp.Having, exp.Qualify
                ):
                    for column in clause.find_all(exp.Column):
                        parent = names.get(column.table)
                        if parent:
                            used.add((parent, column.name, clause.key))
                        elif column.table in ctes:
                            sub = next(
                                cte.this
                                for cte in qualified.find_all(exp.CTE)
                                if cte.alias == column.table
                            )
                            for n in lineage(
                                column.name, sub, schema=schemas, dialect="bigquery"
                            ).walk():
                                if isinstance(n.expression, exp.Table):
                                    used.add(
                                        (
                                            n.expression.name,
                                            n.name.rsplit(".", 1)[-1],
                                            clause.key,
                                        )
                                    )
                        else:
                            uncertain.add(table)
                for parent, column, kind in sorted(used):
                    if column not in schemas.get(parent, {}):
                        uncertain.add(table)
                        continue
                    edges.append(
                        {
                            "source": f"{parent}.{column}",
                            "target": target,
                            "kind": kind,
                            "origin": "sqlglot",
                            "locator": f"{path}#L1-L{len(text.splitlines())}",
                        }
                    )
        except (
            sqlglot.errors.SqlglotError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
        ):
            uncertain.add(table)
    for edge in edges:
        graph.add_edge(edge["source"], edge["target"])
    for target in {e["target"] for e in observed}:
        origins = [
            {
                e["source"]
                for e in edges
                if e["origin"] == o and e["target"] == target and e["kind"] == "value"
            }
            for o in ("openlineage", "sqlglot")
        ]
        if all(origins) and origins[0] != origins[1]:
            uncertain.add(target.rsplit(".", 1)[0])
            warnings.append("Conflicting lineage for " + target)
    impacts = []
    for dashboard, meta in dashboards.items():
        for field in meta.get("fields", []):
            path = []
            for start in changed:
                if start == field:
                    path = [field]
                    break
                if (
                    start in graph
                    and field in graph
                    and nx.has_path(graph, start, field)
                ):
                    path = nx.shortest_path(graph, start, field)
                    break
            ancestors = nx.ancestors(graph, field) if field in graph else set()
            unknown = any(n.rsplit(".", 1)[0] in uncertain for n in {field, *ancestors})
            state = (
                "unknown"
                if unknown
                else "affected"
                if path
                else "not_affected"
                if field in known and changed and not uncertain
                else "unknown"
            )
            impacts.append(
                {
                    "dashboard": dashboard,
                    "field": field,
                    "state": state,
                    "path": path,
                    "evidence": [],
                }
            )
    if uncertain:
        warnings.append("Incomplete SQL lineage for " + ", ".join(sorted(uncertain)))
    return AdapterResult(
        "partial" if warnings else "ok",
        {"edges": edges, "impact": impacts},
        warnings=warnings,
    )
