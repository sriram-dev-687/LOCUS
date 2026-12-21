"""Deterministic correlation over the masked ledger."""

import json
from datetime import UTC, datetime, timedelta

import networkx as nx
import sqlglot
from drain3 import TemplateMiner
from drain3.template_miner_config import TemplateMinerConfig
from sqlglot import exp

from .models import Citation, Claim, Detection, Evidence, Model, Radius

FIELDS = ("config", "schema", "code_version", "iam", "data_profile", "log_templates")
BAD = {"failed", "error", "critical", "failure", "breached", "firing", "unhealthy"}
GOOD = {"success", "ok", "healthy", "passed", "resolved"}


def cite(item: Evidence) -> Citation:
    """Quote the exact retrieved record."""
    return Citation(id=item.id, quote=item.excerpt)


def claim(text: str, items) -> Claim:
    """Bind a derived statement to its supporting observations."""
    return Claim(text=text, evidence=tuple(cite(i) for i in items))


class Event(Model):
    item: Evidence
    data: dict
    component: str
    when: datetime | None
    status: str

    @property
    def source(self):
        """Return the originating read method."""
        return self.item.source


def event(item: Evidence) -> Event:
    """Parse only structured fields, treating prose as opaque."""
    try:
        d = json.loads(item.excerpt)
    except ValueError:
        d = {}
    if not isinstance(d, dict):
        d = {}
    try:
        stamp = datetime.fromisoformat(str(d.get("timestamp", d.get("time"))))
        when = stamp.astimezone(UTC) if stamp.tzinfo else None
    except ValueError:
        when = None
    return Event(
        item=item,
        data=d,
        component=str(
            d.get("component") or d.get("service") or d.get("table") or "unknown"
        ),
        when=when,
        status=str(d.get("status", d.get("level", ""))).lower(),
    )


def ordered(events):
    """Sort with stable tie breaks and undated evidence last."""
    return sorted(
        events, key=lambda e: (e.when or datetime.max.replace(tzinfo=UTC), e.item.id)
    )


def lineage(events):
    """Combine explicit dependencies with read-only SQL syntax analysis."""
    graph = nx.DiGraph()
    for e in events:
        graph.add_node(e.component)
        parents = e.data.get("upstream", [])
        if isinstance(parents, list):
            graph.add_edges_from(
                (p, e.component) for p in parents if isinstance(p, str) and p
            )
        sql = e.data.get("sql")
        if isinstance(sql, str):
            try:
                query = sqlglot.parse_one(sql)
                aliases = {cte.alias for cte in query.find_all(exp.CTE)}
                graph.add_edges_from(
                    (t.name, e.component)
                    for t in query.find_all(exp.Table)
                    if t.name and t.name not in aliases and t.name != e.component
                )
            except sqlglot.errors.SqlglotError:
                continue
    return graph


class Correlation:
    """One connected alert group with deterministic first failure and snapshots."""

    def __init__(self, events: list[Event], org: dict, org_entry: Evidence):
        self.org_entry = org_entry
        graph = lineage(events)
        seed = next(e for e in events if e.source == "list_alerts")
        connected = nx.node_connected_component(graph.to_undirected(), seed.component)
        self.events = ordered(e for e in events if e.component in connected)
        alerts = {}
        for e in self.events:
            if e.source == "list_alerts":
                alerts.setdefault(
                    (e.component, str(e.data.get("category")), e.status), e
                )
        self.alerts = list(alerts.values())
        recovered = {}
        for e in self.events:
            if (
                e.source == "get_run_history"
                and e.status in GOOD
                and e.when
                and (not seed.when or e.when <= seed.when)
            ):
                recovered[e.component] = e.when
        anomalous = [
            e
            for e in self.events
            if e.source in {"get_metrics", "read_logs", "get_run_history"}
            and (e.status in BAD or e.data.get("anomaly") is True)
            and (not e.when or not seed.when or e.when <= seed.when)
            and (
                not e.when
                or e.component not in recovered
                or e.when > recovered[e.component]
            )
        ]
        nodes = {e.component for e in anomalous + self.alerts if e.status not in GOOD}
        roots = [
            e
            for e in anomalous + self.alerts
            if e.component in nodes and not nx.ancestors(graph, e.component) & nodes
        ]
        self.first = ordered(roots or anomalous or self.alerts)[0]
        self.node = self.first.component
        self.radius = Radius(
            upstream=sorted(nx.ancestors(graph, self.node)),
            downstream=sorted(nx.descendants(graph, self.node)),
        )
        self.local = [e for e in self.events if e.component == self.node]
        self.timeline = [
            {
                "timestamp": e.when.isoformat(),
                "component": e.component,
                "event": e.status or e.source,
                "evidence": e.item.id,
            }
            for e in self.events
            if e.when
        ]
        self.real = bool(
            anomalous
            or any(
                e.status not in GOOD and e.data.get("false_alarm") is not True
                for e in self.alerts
            )
        )
        self.org = org
        runs = [e for e in self.local if e.source == "get_run_history" and e.when]
        latest_success = next(
            (
                e
                for e in reversed(runs)
                if e.status in GOOD and (not seed.when or e.when <= seed.when)
            ),
            None,
        )
        self.bad = next(
            (
                e
                for e in runs
                if e.status in BAD
                and (not latest_success or e.when > latest_success.when)
                and (not seed.when or e.when <= seed.when)
            ),
            None,
        )
        cutoff = self.bad.when if self.bad else self.first.when
        self.good = next(
            (
                e
                for e in reversed(runs)
                if e.status in GOOD and cutoff and e.when < cutoff
            ),
            None,
        )
        self.changes = [
            e
            for e in self.local
            if e.source in {"list_changes", "list_repo_commits"}
            and cutoff
            and e.when
            and cutoff - timedelta(hours=24) <= e.when <= cutoff
            and (not self.good or e.when > self.good.when)
        ]
        self.diff = {}
        self.templates = {}
        miner = TemplateMiner(config=TemplateMinerConfig())
        for e in self.local:
            if e.source == "read_logs":
                for line in str(e.data.get("message", e.item.excerpt)).splitlines():
                    template = miner.add_log_message(line)["template_mined"]
                    self.templates.setdefault(
                        str(e.data.get("run_id", "unassigned")), set()
                    ).add(template)
        if self.good and self.bad:
            for field in FIELDS:
                values = [r.data.get(field) for r in (self.good, self.bad)]
                if field == "log_templates" and values == [None, None]:
                    values = [
                        sorted(self.templates.get(str(r.data.get("run_id")), []))
                        or None
                        for r in (self.good, self.bad)
                    ]
                if None not in values:
                    self.diff[field] = values

    def detect(self, book) -> Detection:
        """Grade exposure using downstream ownership, SLA and observed anomalies."""
        affected = [self.node, *self.radius.downstream]
        tables = self.org.get("tables", {})
        dashboards = [
            d for n in affected for d in tables.get(n, {}).get("dashboards", [])
        ]
        owners = [o for n in affected for o in tables.get(n, {}).get("owners", [])]
        late = any(
            e.data.get("sla_breached") is True
            or (
                isinstance(e.data.get("delay_minutes"), (int, float))
                and e.data["delay_minutes"]
                > tables.get(e.component, {}).get("sla_minutes", float("inf"))
            )
            for e in self.events
        )
        level = (
            (
                "HIGH"
                if late or len(affected) > 3
                else "MEDIUM"
                if dashboards or len(affected) > 1
                else "LOW"
            )
            if self.real
            else "INFO"
        )
        reason = (
            (
                "Active signal"
                if self.real
                else "Healthy or explicitly false signal without corroborating failures"
            )
            + f". SLA breach {late}. Downstream nodes {len(affected) - 1}. Dashboards {dashboards}. Owners {owners}."
        )
        return Detection(
            is_real_incident=self.real,
            failure_class=book.failure_class,
            severity=level,
            severity_justification=[
                claim(
                    reason,
                    [
                        e.item
                        for e in self.events
                        if e.source in {"get_metrics", "list_alerts", "get_run_history"}
                        or e == self.first
                    ]
                    + [self.org_entry],
                )
            ],
            first_affected_component=self.node,
            grouped_alerts=[e.item.id for e in self.alerts],
        )
