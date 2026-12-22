"""Read OpenLineage run events without a server."""

import json
from datetime import datetime

from .base import AdapterResult


def parse(records):
    runs = []
    edges = []
    links = []
    warnings = []
    for loc, line in records:
        try:
            data = json.loads(line)
            stamp = data["eventTime"]
            if not datetime.fromisoformat(stamp).tzinfo:
                raise ValueError()
            state = {
                "START": "running",
                "COMPLETE": "success",
                "ABORT": "failed",
                "FAIL": "failed",
                "RUNNING": "running",
                "OTHER": "other",
            }[data["eventType"]]
            job = data["job"]
            run = data["run"]["runId"]
            name = job["namespace"] + "/" + job["name"]
            inputs = data.get("inputs", [])
            outputs = data.get("outputs", [])
            if (
                not all(
                    isinstance(v, str) and v
                    for v in [job["name"], job["namespace"], run]
                )
                or not isinstance(inputs, list)
                or not isinstance(outputs, list)
            ):
                raise ValueError()
            source = [t["name"] for t in inputs]
            row = {
                "component": name,
                "timestamp": stamp,
                "status": state,
                "run_id": run,
                "upstream": source,
                "origin": "openlineage",
            }
            snapshots = {}
            new_links = []
            new_edges = []
            for output in outputs:
                table = output["name"]
                new_links.append(
                    (
                        loc,
                        {
                            "component": table,
                            "upstream": [name],
                            "timestamp": stamp,
                            "origin": "openlineage",
                        },
                    )
                )
                facets = output.get("facets", {})
                for f in facets.get("schema", {}).get("fields", []):
                    snapshots[table + "." + f["name"]] = f["type"]
                fields = facets.get("columnLineage", {}).get("fields", {})
                if not fields:
                    warnings.append("Missing columnLineage facet at " + loc)
                for column, info in fields.items():
                    for parent in info["inputFields"]:
                        new_edges.append(
                            {
                                "source": parent["name"] + "." + parent["field"],
                                "target": table + "." + column,
                                "origin": "openlineage",
                                "locator": loc,
                                "kind": "value",
                            }
                        )
            if snapshots:
                row["schema"] = snapshots
            elif outputs:
                warnings.append("Missing schema facet at " + loc)
            if "inputs" not in data or "outputs" not in data:
                warnings.append("Incomplete dataset scope at " + loc)
            runs.append((loc, row))
            edges.extend(new_edges)
            links.extend(new_links)
        except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
            warnings.append("Invalid OpenLineage event at " + loc)
    return AdapterResult(
        "partial" if warnings else "ok",
        {"runs": runs, "links": links, "edges": edges},
        warnings=warnings[:32],
    )
