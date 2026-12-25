"""Deterministic correlation over the masked ledger."""

import json
from datetime import UTC, datetime, timedelta
from math import isfinite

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


def _parse_ts(raw) -> datetime | None:
    if not raw:
        return None
    try:
        stamp = datetime.fromisoformat(str(raw))
        return stamp.astimezone(UTC) if stamp.tzinfo else None
    except ValueError:
        return None


def _run_key(run: Event) -> str:
    rid = run.data.get("run_id")
    return str(rid) if rid not in (None, "") else run.item.id


def work_scope(row: Event):
    """A successful sibling partition is not a retry of the failed work item."""
    fields = ("partition", "partition_id", "shard", "tenant", "package", "object_key")
    return (
        row.component,
        *(
            (k, str(row.data[k]))
            for k in fields
            if type(row.data.get(k)) in (str, int) and row.data[k] != ""
        ),
    )


def _run_windows(
    runs: list[Event], seed_when: datetime | None
) -> list[tuple[Event, str, datetime, datetime, bool]]:
    """Build [start, end] windows per run from explicit bounds or adjacent run timestamps."""
    windows: list[tuple[Event, str, datetime, datetime, bool]] = []
    max_dt = datetime.max.replace(tzinfo=UTC)
    for i, r in enumerate(runs):
        key = _run_key(r)
        explicit_start = _parse_ts(
            r.data.get("start_time") or r.data.get("started_at") or r.data.get("start")
        )
        explicit_end = _parse_ts(
            r.data.get("end_time") or r.data.get("ended_at") or r.data.get("end")
        )
        if explicit_start is not None and explicit_end is not None:
            windows.append((r, key, explicit_start, explicit_end, True))
            continue
        start = explicit_start or r.when
        if start is None:
            continue
        if i + 1 < len(runs) and runs[i + 1].when is not None:
            windows.append((r, key, start, runs[i + 1].when, False))
        else:
            end = max(seed_when, start) if seed_when else max_dt
            windows.append((r, key, start, end, True))
    return windows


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
    # Span parentage gives direction. Shared identifiers alone only establish association.
    spans = {
        e.data["span_id"]: e.component
        for e in events
        if isinstance(e.data.get("span_id"), str)
    }
    for e in events:
        parent = spans.get(str(e.data.get("parent_span_id") or ""))
        if parent and parent != e.component:
            graph.add_edge(parent, e.component)
        for name in ("upstream_run_id", "parent_run_id"):
            if e.data.get(name):
                matches = {
                    r.component for r in events if r.data.get("run_id") == e.data[name]
                }
                if len(matches) == 1 and e.component not in matches:
                    graph.add_edge(matches.pop(), e.component)
    return graph


def signal_rank(e):
    active = e.status in BAD or e.data.get("anomaly") is True
    inactive = e.status in GOOD or e.data.get("false_alarm") is True
    return (
        2 if active and not inactive else 0 if inactive else 1,
        e.when or datetime.min.replace(tzinfo=UTC),
        e.component,
        e.item.id,
    )


def groups(events, graph):
    undirected = graph.to_undirected()
    links = {}
    for e in events:
        for field in ("trace_id", "run_id"):
            value = e.data.get(field)
            if isinstance(value, str) and value and e.component != "unknown":
                other = links.setdefault((field, value), e.component)
                undirected.add_edge(e.component, other)
    parts = []
    by_node = {}
    for e in events:
        by_node.setdefault(e.component, []).append(e)
    for nodes in nx.connected_components(undirected):
        members = [e for node in sorted(nodes) for e in by_node.get(node, ())]
        alerts = [e for e in members if e.source == "list_alerts"]
        if not alerts:
            continue
        latest = {}
        for e in ordered(alerts):
            latest[e.component, str(e.data.get("category", ""))] = e
        seed = max(latest.values(), key=signal_rank)
        parts.append((seed, members))
    return sorted(parts, key=lambda x: signal_rank(x[0]), reverse=True)


def sla_status(events, tables, cutoff):
    """Use the latest comparable observation per component, not historical breaches."""
    latest = {}
    for e in ordered(events):
        if e.source not in {"get_metrics", "get_run_history", "list_alerts"}:
            continue
        if cutoff and (not e.when or e.when > cutoff):
            continue
        flag = e.data.get("sla_breached")
        delay = e.data.get("delay_minutes")
        limit = tables.get(e.component, {}).get("sla_minutes")
        readings = {flag} if type(flag) is bool else set()
        if (
            all(
                type(v) in (int, float) and 0 <= v < 1e100 and isfinite(v)
                for v in (delay, limit)
            )
            and limit
        ):
            readings.add(delay > limit)
        if (
            not readings
            and "delay_minutes" not in e.data
            and "sla_breached" not in e.data
        ):
            continue
        if e.component not in latest or latest[e.component][0] != e.when:
            latest[e.component] = (e.when, set())
        latest[e.component][1].update(readings)
    values = [v for _, v in latest.values()]
    if {True} in values:
        return "breached"
    if any(len(v) > 1 for v in values):
        return "conflicting evidence"
    if values and all(v == {False} for v in values):
        return "within target"
    return "not established"


class Correlation:
    """One connected alert group with deterministic first failure and snapshots."""

    def __init__(
        self, events: list[Event], org: dict, org_entry: Evidence | None = None
    ):
        self.org_entry = org_entry
        self.all_events = events
        graph = lineage(events)
        self.graph = graph
        parts = groups(events, graph)
        seed, members = parts[0]
        self.seed = seed
        self.secondary = parts[1:]
        self.others = [
            {
                "component": a.component,
                "status": a.status or "unverified",
                "reason": "Separate component without a dependency or matching run",
                "assessment": "recovered"
                if a.status == "resolved"
                else "false alarm"
                if a.status in GOOD or a.data.get("false_alarm") is True
                else "requires investigation",
                "evidence": a.item.id,
            }
            for a, _ in parts[1:]
        ]
        self.events = ordered(members)
        connected = {r.component for r in self.events}
        self.unlinked = sorted(
            {
                e.component
                for e in events
                if e.component not in connected
                and e.status in BAD
                and e.source in {"get_run_history", "read_logs"}
            }
        )
        alerts = {}
        for e in self.events:
            if e.source == "list_alerts":
                alerts.setdefault(
                    (e.component, str(e.data.get("category")), e.status), e
                )
        alerts.pop((seed.component, str(seed.data.get("category")), seed.status), None)
        self.alerts = [seed, *alerts.values()]
        recovered = {}
        for e in self.events:
            if (
                e.source == "get_run_history"
                and e.status in GOOD
                and e.when
                and (not seed.when or e.when <= seed.when)
            ):
                recovered[work_scope(e)] = e.when
        anomalous = [
            e
            for e in self.events
            if e.source in {"get_metrics", "read_logs", "get_run_history"}
            and (e.status in BAD or e.data.get("anomaly") is True)
            and (not e.when or not seed.when or e.when <= seed.when)
            and (
                not e.when
                or work_scope(e) not in recovered
                or e.when >= recovered[work_scope(e)]
            )
        ]
        nodes = {e.component for e in anomalous + self.alerts if e.status not in GOOD}
        roots = [
            e
            for e in anomalous + self.alerts
            if e.component in nodes and not nx.ancestors(graph, e.component) & nodes
        ]
        self.first = ordered(roots or anomalous or self.alerts)[0]
        self.competing_roots = {}
        for root in ordered(roots):
            if root.component != seed.component and root.source != "list_alerts":
                self.competing_roots.setdefault(root.component, root)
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
        normal_band = any(
            e.source == "get_metrics"
            and e.component == seed.component
            and all(
                type(e.data.get(k)) in (float, int)
                for k in ("normal_min", "normal_max", "value")
            )
            and e.data["normal_min"] <= e.data["value"] <= e.data["normal_max"]
            and (not seed.when or not e.when or e.when <= seed.when)
            for e in self.events
        )
        if seed.status == "resolved" or (
            not anomalous
            and any(
                e.status in BAD
                and e.when
                and work_scope(e) in recovered
                and e.when < recovered[work_scope(e)]
                for e in self.events
                if e.component == seed.component
            )
        ):
            self.assessment = "recovered"
            self.real = None
        elif anomalous:
            self.assessment = "confirmed"
            self.real = True
        elif normal_band or seed.status in GOOD or seed.data.get("false_alarm") is True:
            self.assessment = "false alarm"
            self.real = False
        else:
            self.assessment = "insufficient evidence"
            self.real = None
        self.org = org
        runs = [e for e in self.local if e.source == "get_run_history" and e.when]
        self.bad = next(
            (
                e
                for e in runs
                if e.status in BAD
                and (
                    work_scope(e) not in recovered or e.when >= recovered[work_scope(e)]
                )
                and (not seed.when or e.when <= seed.when)
            ),
            None,
        )
        cutoff = self.bad.when if self.bad else self.first.when
        self.good = next(
            (
                e
                for e in reversed(runs)
                if e.status in GOOD
                and cutoff
                and e.when < cutoff
                and work_scope(e) == work_scope(self.bad or self.first)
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
        self.templates: dict[str, set[str]] = {}
        self.new_log_templates: list[str] = []
        miner = TemplateMiner(config=TemplateMinerConfig())
        run_windows = _run_windows(runs, seed.when)
        run_id_keys = {
            str(r.data["run_id"]): key
            for r, key, _, _, _ in run_windows
            if r.data.get("run_id") not in (None, "")
        }
        for e in self.local:
            if e.source == "read_logs":
                raw_rid = e.data.get("run_id")
                rid = str(raw_rid) if raw_rid not in (None, "") else None
                target_key: str | None = None
                if rid is not None and rid in run_id_keys:
                    target_key = run_id_keys[rid]
                elif e.when is not None:
                    for _, key, start, end, inclusive_end in run_windows:
                        if start <= e.when and (
                            e.when <= end if inclusive_end else e.when < end
                        ):
                            target_key = key
                            break
                bucket = target_key or (rid if rid is not None else "unassigned")
                for line in str(e.data.get("message", e.item.excerpt)).splitlines():
                    if not line.strip():
                        continue
                    template = miner.add_log_message(line)["template_mined"]
                    self.templates.setdefault(bucket, set()).add(template)
        if self.good and self.bad:
            good_key = _run_key(self.good)
            bad_key = _run_key(self.bad)
            for field in FIELDS:
                values = [r.data.get(field) for r in (self.good, self.bad)]
                if field == "log_templates" and values == [None, None]:
                    good_t = sorted(self.templates.get(good_key, ()))
                    bad_t = sorted(self.templates.get(bad_key, ()))
                    self.new_log_templates = sorted(set(bad_t) - set(good_t))
                    values = [good_t, bad_t] if (good_t or bad_t) else [None, None]
                elif field == "log_templates" and all(
                    isinstance(v, list) for v in values
                ):
                    self.new_log_templates = sorted(set(values[1]) - set(values[0]))
                if None not in values:
                    self.diff[field] = values

    def radius_for(self, origin):
        return Radius(
            upstream=sorted(nx.ancestors(self.graph, origin)),
            downstream=sorted(nx.descendants(self.graph, origin)),
        )

    def detect(self, book, origin=None) -> Detection:
        """Grade exposure using downstream ownership, SLA and observed anomalies."""
        origin = origin or self.node
        affected = [origin, *self.radius_for(origin).downstream]
        tables = self.org.get("tables", {})
        dashboards = [
            d for n in affected for d in tables.get(n, {}).get("dashboards", [])
        ]
        owners = [o for n in affected for o in tables.get(n, {}).get("owners", [])]
        observations = [
            e
            for e in self.events
            if e.component in affected
            and (not self.seed.when or not e.when or e.when <= self.seed.when)
            and (
                e.source in {"get_metrics", "list_alerts", "get_run_history"}
                or e == self.first
            )
        ]
        sla = sla_status(observations, tables, self.seed.when)
        level = (
            (
                "HIGH"
                if sla == "breached"
                or len(affected) > 3
                or any(
                    tables.get(n, {}).get("critical")
                    or tables.get(n, {}).get("business_impact") == "high"
                    for n in affected
                )
                else "MEDIUM"
                if dashboards or len(affected) > 1
                else "LOW"
            )
            if self.real
            else "INFO"
        )
        reason = (
            (self.assessment.capitalize())
            + f". SLA: {sla}. Downstream nodes: {len(affected) - 1}. "
            + f"Dashboards: {', '.join(dashboards) or 'not supplied'}. "
            + f"Owners: {', '.join(owners) or 'not supplied'}."
        )
        return Detection(
            is_real_incident=self.real,
            candidates=getattr(self, "candidates", []),
            assessment=self.assessment,
            other_groups=self.others,
            failure_class=book.failure_class,
            severity=level,
            severity_justification=[
                claim(
                    reason,
                    [e.item for e in observations or [self.seed]]
                    + ([self.org_entry] if self.org_entry else []),
                )
            ],
            first_affected_component=origin,
            grouped_alerts=[e.item.id for e in self.alerts],
        )
