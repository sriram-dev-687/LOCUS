"""Bounded query planning. The model selects a specific validated query ID."""

from datetime import timedelta

from .correlate import event
from .playbooks import candidates
from .security import quarantine


def candidate_queries(session):
    """Build bounded read-only follow-up queries for the active incident."""
    c = session.c
    options = [("list_repo_files", {}), ("list_repo_commits", {})]
    needles = []
    for candidate in [
        c.node,
        c.seed.component,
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
        [session.c.first.item],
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
        records = session.read(tool, **kwargs)
        session.log(
            "exploration",
            gap=gap,
            query=query_id,
            outcome="found" if records else "no data",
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
