"""Metric, pod/event and lineage observations with fixed operator scope."""

import math
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from .remote import Name, Service, segment


class Metrics(Service):
    kind: Literal["prometheus", "grafana"]
    datasource: Name | None = None
    query: str = Field(min_length=1, max_length=1024)
    metric: Name
    until: AwareDatetime
    minutes: int = Field(default=10, ge=1, le=60)
    above: float | None = Field(default=None, allow_inf_nan=False)

    @model_validator(mode="after")
    def target(self):
        if bool(self.datasource) != (self.kind == "grafana"):
            raise ValueError("Grafana requires one Prometheus datasource UID")
        return self

    def read(self, reader):
        prefix = (
            f"/api/datasources/proxy/uid/{segment(self.datasource)}"
            if self.datasource
            else ""
        )
        start = self.until - timedelta(minutes=self.minutes)
        obj = reader.get(
            prefix + "/api/v1/query_range",
            params={
                "query": self.query,
                "start": start.timestamp(),
                "end": self.until.timestamp(),
                "step": 60,
                "timeout": "5s",
            },
        )
        if (
            obj["status"] != "success"
            or obj.get("warnings")
            or obj["data"]["resultType"] != "matrix"
        ):
            raise ValueError("Incomplete metric window")
        (series,) = obj["data"]["result"]
        for ts, raw in series["values"]:
            stamp = datetime.fromtimestamp(float(ts), UTC)
            value = float(raw)
            if not math.isfinite(value) or not start <= stamp <= self.until:
                raise ValueError("Invalid metric sample")
            row = {
                "component": self.component,
                "timestamp": stamp.isoformat(),
                "metric": self.metric,
                "value": value,
            }
            if self.above is not None:
                row.update(anomaly=value > self.above, threshold=self.above)
            yield "get_metrics", row


class Kubernetes(Service):
    kind: Literal["kubernetes"]
    namespace: Name
    pod: Name

    def read(self, reader):
        base = f"/api/v1/namespaces/{segment(self.namespace)}"
        pod = reader.get(base + "/pods/" + segment(self.pod))
        meta = pod["metadata"]
        if meta["namespace"] != self.namespace or meta["name"] != self.pod:
            raise ValueError("Mismatched pod")
        common = {
            "component": self.component,
            "namespace": self.namespace,
            "pod": self.pod,
        }
        # Never put pod specs, environment variables or secret references into evidence.
        yield "read_logs", {**common, "phase": pod["status"]["phase"]}
        for container in pod["status"].get("containerStatuses", []):
            for state in ("state", "lastState"):
                exit_info = container.get(state, {}).get("terminated")
                if exit_info:
                    yield (
                        "read_logs",
                        {
                            **common,
                            "container": container["name"],
                            "timestamp": exit_info.get("finishedAt"),
                            "status": "error" if exit_info["exitCode"] else "info",
                            "message": exit_info.get("reason", ""),
                            "exit_code": exit_info["exitCode"],
                        },
                    )
        events = reader.get(
            base + "/events",
            params={"fieldSelector": "involvedObject.uid=" + meta["uid"], "limit": 100},
        )
        if events["metadata"].get("continue"):
            raise ValueError("Partial event page")
        for event in events["items"]:
            if event["involvedObject"]["uid"] != meta["uid"]:
                raise ValueError("Unrelated pod event")
            yield (
                "read_logs",
                {
                    **common,
                    "timestamp": event.get("lastTimestamp")
                    or event.get("eventTime")
                    or event.get("firstTimestamp"),
                    "message": event["message"],
                    "reason": event["reason"],
                    "status": event["type"],
                },
            )


class Marquez(Service):
    kind: Literal["marquez"]
    namespace: Name
    job: Name

    def read(self, reader):
        graph = reader.get(
            "/api/v1/lineage",
            params={"nodeId": f"job:{self.namespace}:{self.job}", "depth": 1},
        )
        (job,) = [
            node
            for node in graph["graph"]
            if node["id"] == f"job:{self.namespace}:{self.job}"
        ]
        for key in ("inEdges", "outEdges"):
            for edge in job.get(key, []):
                upstream = edge["origin"]
                downstream = edge["destination"]
                if job["id"] not in (upstream, downstream):
                    raise ValueError("Unrelated lineage edge")
                yield (
                    "read_logs",
                    {
                        "component": self.component
                        if downstream == job["id"]
                        else downstream,
                        "upstream": [
                            self.component if upstream == job["id"] else upstream
                        ],
                        "origin": "marquez",
                    },
                )
