"""Bounded query planning. The model selects a specific validated query ID."""

from datetime import timedelta

from .correlate import BAD, cite, event
from .models import Hypothesis
from .playbooks import candidates
from .security import quarantine


def evidence_window(c, balance=None):
    """Keep relevant upstream observations even when their exit status is green."""
    if balance:
        primary = [c.first, balance.writer, balance.source]
        return _unique([e.item for e in primary] + balance.support())
    nearby = [
        e
        for e in c.events
        if e.when
        and c.seed.when
        and c.seed.when - timedelta(hours=24) <= e.when <= c.seed.when
        and (not c.good or e.when >= c.good.when)
        and e.source in {"get_metrics", "get_run_history", "read_logs"}
        and (e.component == c.node or e.component in c.radius.upstream)
    ]
    # Prefer one observation per component and source over repeated log lines.
    by_source = {}
    for e in nearby:
        key = e.component, e.source
        if key not in by_source or e.status in BAD or by_source[key].status not in BAD:
            by_source[key] = e
    priority = [c.first, c.seed, c.bad, *by_source.values(), c.good, *c.changes[-1:]]
    return _unique([e.item for e in priority if e])


def _unique(items):
    return list({e.id: e for e in items}.values())[:10]


def compare_observations(session):
    """The model can compose a new falsifiable relation, never execute code.

    Even an exactly matched prediction is a lead, not proof of causality.
    """
    choices = {}
    for i, item in enumerate(session.window):
        if len(choices) >= 16:
            break
        e = event(item)
        if (
            e.source not in {"get_metrics", "get_run_history", "read_logs"}
            or not e.when
        ):
            continue
        for field, value in e.data.items():
            if (
                type(value) in (int, float)
                and abs(value) <= 10**15
                and field.isidentifier()
                and len(field) <= 48
                and field not in {"id", "run_id", "timestamp"}
            ):
                choices[f"{i}.{field}"] = (e, field, value)
            if len(choices) >= 16:
                break
    if len({e.item.id for e, _, _ in choices.values()}) < 2:
        return None
    decision = session.ask(
        "compare",
        {
            "choices": ["less", "greater", "equal", "unrelated"],
            "fields": {k: [e.component, v] for k, (e, _, v) in choices.items()},
        },
        session.window,
    )
    if (
        decision.choice not in {"less", "greater", "equal"}
        or decision.left not in choices
        or decision.right not in choices
    ):
        return None
    a, key_a, x = choices[decision.left]
    b, key_b, y = choices[decision.right]
    if a.item.id == b.item.id:
        return None
    matched = {"less": x < y, "greater": x > y, "equal": x == y}[decision.choice]
    operator = {"less": "<", "greater": ">", "equal": "="}[decision.choice]
    return Hypothesis(
        id="observed_comparison",
        claim=f"Test whether {a.component}.{key_a} {operator} {b.component}.{key_b}",
        predictions=[
            f"Observed {x} versus {y}. Verify matching units and scope before inferring a cause."
        ],
        status="inconclusive" if matched else "rejected",
        evidence=[cite(a.item), cite(b.item)],
    )


def candidate_queries(session):
    """Build bounded read-only follow-up queries for the active incident."""
    c = session.c
    options = [("list_repo_files", {}), ("list_repo_commits", {})]
    needles = []
    for candidate in [
        *sorted(c.graph.predecessors(c.node))[:2],
        c.node,
        c.seed.component,
        *c.radius.upstream[:3],
        *(row["field"].split(".")[-1] for row in session.analysis.get("facts", [])),
    ]:
        if (
            candidate
            and candidate != "unknown"
            and 0 < len(candidate) <= 96
            and not quarantine(candidate).flagged
            and candidate not in needles
        ):
            needles.append(candidate)
    for needle in needles[:4]:
        options.append(("search_logs", {"needle": needle}))
    if c.seed.when:
        start = c.seed.when - timedelta(hours=12)
        options.extend(
            [
                ("get_metric_window", {"start": start, "end": c.seed.when}),
                ("list_changes", {"window": (start, c.seed.when)}),
            ]
        )
    for path in sorted(session.assets)[:4]:
        if path.startswith("repo/") and not quarantine(path).flagged:
            options.extend(
                [
                    ("read_repo_range", {"path": path, "start": 1, "end": 60}),
                    ("repo_blame", {"path": path, "line": 1}),
                ]
            )
    return {f"{tool}-{i}": (tool, kwargs) for i, (tool, kwargs) in enumerate(options)}


def explore(session, gap, *, exhaustive: bool = False) -> str | None:
    requests = {
        k: v for k, v in candidate_queries(session).items() if k not in session.queried
    }
    cap = 12 if exhaustive else 6
    if not requests or len(session.queried) >= cap or not session.budget.allow():
        return None
    decision = session.ask(
        "explore",
        {
            "choices": list(requests),
            "gap": gap[:360],
            "queries": {k: str(v) for k, v in requests.items()},
        },
        session.window,
    )
    order = []
    if decision.choice in requests:
        order.append(decision.choice)
    if exhaustive:
        order.extend(k for k in requests if k not in order)
    ran = []
    for query_id in order:
        if len(session.queried) >= cap or not session.budget.allow():
            break
        tool, kwargs = requests[query_id]
        session.queried.add(query_id)
        known = set(session.ledger.items)
        records = session.read(tool, **kwargs)
        fresh = [r for r in records if r.id not in known]
        if fresh:
            session.window = _unique(
                [session.c.first.item, *fresh[:3], *session.window]
            )
        session.log(
            "exploration",
            gap=gap,
            query=query_id,
            outcome="found" if fresh else "already seen" if records else "no data",
            evidence=[e.id for e in records],
        )
        ran.append(tool)
        if session.book.failure_class == "unknown" and records:
            choices = candidates(session.books, [event(r) for r in records])
            if choices != ["unknown"]:
                session.book = session.books[choices[0]]
                session.log(
                    "new_hypotheses",
                    family=choices[0],
                    evidence=[e.id for e in records],
                )
    if not ran:
        return None
    tools = list(dict.fromkeys(ran))
    return "Deeper investigation pass: ran " + ", ".join(tools)
