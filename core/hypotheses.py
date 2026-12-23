"""Check falsifiable hypotheses without executing model-generated instructions."""

from .correlate import BAD, GOOD, cite
from .models import Hypothesis


def check(expect, rows, c):
    """Return tri-state prediction outcome and supporting or conflicting records."""
    op, _, key = expect.partition(":")
    from .predicates import REGISTRY, evaluate

    if op in REGISTRY:
        return evaluate(op, key, rows, c)
    available = {r.id for r in rows}
    local = [
        e
        for e in c.local
        if e.item.id in available
        and (not c.seed.when or not e.when or e.when <= c.seed.when)
    ]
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


def _same_revision(c, balance, records):
    writer = balance.writer
    revision = writer.data.get("code_version")
    if (
        not isinstance(revision, (str, int))
        or not revision
        or "[" in str(revision)
        or "<" in str(revision)
    ):
        return None
    previous = next(
        (
            e
            for e in reversed(c.events)
            if e.source == "get_run_history"
            and e.component == writer.component
            and e.when
            and e.when < writer.when
            and e.status in GOOD
        ),
        None,
    )
    if (
        previous
        and previous.data.get("code_version") == revision
        and {previous.item.id, writer.item.id} <= {r.id for r in records}
    ):
        return [previous.item, writer.item]
    return None


def investigate(book, c, read, commits=(), balance=None):
    """Evaluate each paired check, retaining refutations and ranking survivors."""
    results = []
    for h in book.hypothesis_templates:
        refs = {}
        outcomes = []
        checks = []
        for rule, prediction in zip(h.checks, h.predictions, strict=True):
            records = read(rule.tool, **rule.args_template)
            if (
                rule.tool == "list_changes"
                and rule.expect.startswith("change:")
                and "list_repo_commits" in book.tools
            ):
                records = (*records, *commits)
            ok, items = check(rule.expect, records, c)
            if balance and rule.expect == "diff:code_version" and ok is None:
                matching = _same_revision(c, balance, records)
                if matching:
                    ok, items = False, matching
                    prediction = (
                        f"{prediction}. {balance.writer.component} reported the same revision as its previous "
                        "successful run. This does not rule out an existing bug."
                    )
            label = {True: "Supported", False: "Contradicted", None: "Not established"}[
                ok
            ]
            checks.append(f"{label}: {prediction}")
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
                    predictions=h.predictions if status == "confirmed" else checks,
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
