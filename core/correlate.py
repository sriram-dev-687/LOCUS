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
