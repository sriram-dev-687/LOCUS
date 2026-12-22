"""Check falsifiable hypotheses without executing model-generated instructions."""

from .correlate import BAD, cite
from .models import Hypothesis


def check(expect, rows, c):
    """Return tri-state prediction outcome and supporting or conflicting records."""
    op, _, key = expect.partition(":")
    from .predicates import REGISTRY, evaluate

    if op in REGISTRY:
        return evaluate(op, key, rows, c)
    available = {r.id for r in rows}
    local = [e for e in c.local if e.item.id in available]
    if op == "diff":
        pairs = [v for k, v in c.diff.items() if k == key or key == "any"]
        if not pairs or not all(r.item.id in available for r in (c.good, c.bad)):
            return None, []
        return any(a != b for a, b in pairs), [c.good.item, c.bad.item]
    if op == "change":
        matches = [
            e
            for e in c.changes
            if e.item.id in available
            and (key == "any" or e.data.get("kind") in key.split("|"))
        ]
        return (True, [matches[-1].item]) if matches else (None, [])
    if op == "upstream":
        matches = [
            e
            for e in c.events
            if e.item.id in available
            and e.component in c.radius.upstream
            and e.status in BAD
            and e.when
            and c.first.when
            and e.when <= c.first.when
        ]
    elif op == "contains":
        hits = [r for r in rows if key in r.excerpt]
        return (True, hits) if hits else (None, [])
    else:
        matches = [e for e in local if e.data.get(op) == key]
    if not matches:
        return None, []
    e = matches[-1]
    return (e.status in BAD or e.data.get("anomaly") is True), [e.item]


def investigate(book, c, read, commits=()):
    """Evaluate each paired check, retaining refutations and ranking survivors."""
    results = []
    for h in book.hypothesis_templates:
        refs = {}
        outcomes = []
        for rule in h.checks:
            records = read(rule.tool, **rule.args_template)
            if (
                rule.tool == "list_changes"
                and rule.expect.startswith("change:")
                and "list_repo_commits" in book.tools
            ):
                records = (*records, *commits)
            ok, items = check(rule.expect, records, c)
            outcomes.append(ok)
            refs.update({e.id: cite(e) for e in items})
        status = (
            "rejected"
            if False in outcomes
            else "confirmed"
            if all(outcomes)
            else "inconclusive"
        )
        results.append(
            (
                outcomes.count(True),
                Hypothesis(
                    id=h.id,
                    claim=h.statement,
                    status=status,
                    predictions=h.predictions,
                    evidence=list(refs.values()),
                ),
            )
        )
    return [
        h
        for _, h in sorted(
            results, key=lambda p: (p[1].status == "confirmed", p[0]), reverse=True
        )
    ]
