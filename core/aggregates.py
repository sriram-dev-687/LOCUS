"""Static checks on aggregate observations; submitted SQL is never executed."""

import re
from datetime import timedelta

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from .correlate import BAD, cite, work_scope
from .models import Hypothesis
from .observations import Finding


def _missing_column(statement, profile, fields):
    # Only unfiltered, ungrouped SELECTs over one source have the required
    # count semantics. Ignore complex projections rather than inferring them.
    if (
        not isinstance(statement, str)
        or len(statement) > 4096
        or statement.count("(") > 48
    ):
        return None
    try:
        trees = sqlglot.parse(
            statement, read="sqlite", error_level=sqlglot.ErrorLevel.RAISE
        )
    except (SqlglotError, RecursionError, ValueError):
        return None
    if len(trees) != 1 or not isinstance(trees[0], exp.Select):
        return None
    tree = trees[0]
    if any(
        k not in {"expressions", "from_"} and v
        for query in tree.find_all(exp.Select)
        for k, v in query.args.items()
    ):
        return None
    source = tree.args.get("from_")
    if not source or not isinstance(source.this, (exp.Table, exp.Subquery)):
        return None
    columns = {}
    if isinstance(source.this, exp.Subquery):
        inner = source.this.this
        if (
            not isinstance(inner, exp.Select)
            or len(list(tree.find_all(exp.Select))) != 2
        ):
            return None
        for col in inner.expressions:
            if not isinstance(col, exp.Alias) or col.alias in columns:
                return None
            value = col.this
            if isinstance(value, exp.Column):
                columns[col.alias] = value.name
            elif isinstance(value, (exp.JSONExtractScalar, exp.JSONExtract)):
                path = value.expression
                if (
                    not isinstance(path, exp.JSONPath)
                    or len(path.expressions) != 2
                    or not isinstance(path.expressions[1], exp.JSONPathKey)
                ):
                    return None
                columns[col.alias] = path.expressions[1].this
            else:
                return None
    outputs = {}
    for expr in tree.expressions:
        if not isinstance(expr, exp.Alias) or expr.alias not in profile:
            return None
        aggregate = expr.this
        if not isinstance(aggregate, (exp.Count, exp.Sum, exp.Avg, exp.Max, exp.Min)):
            return None
        operand = aggregate.this
        if isinstance(operand, exp.Star) and isinstance(aggregate, exp.Count):
            field = "*"
        elif isinstance(operand, exp.Column):
            field = columns.get(operand.name) if columns else operand.name
            if not isinstance(field, str) or not re.fullmatch(
                r"[A-Za-z_]\w{0,63}", field
            ):
                return None
        else:
            return None
        key = (aggregate.key, field)
        if key in outputs or expr.alias in outputs.values():
            return None
        outputs[key] = expr.alias
    if ("count", "*") not in outputs:
        return None
    n = profile[outputs["count", "*"]]
    if type(n) is not int or n <= 0:
        return None
    candidates = []
    for (func, field), alias in outputs.items():
        count = outputs.get(("count", field))
        if (
            func != "count"
            and count
            and type(profile[count]) is int
            and profile[count] == 0
            and profile[alias] is None
            and field.casefold() not in {k.casefold() for k in fields}
        ):
            candidates.append((field, func.upper(), n))
    return candidates[0] if len(candidates) == 1 else None


def aggregate_gap(c):
    """Explain a missing aggregate value, not why the producer omitted a field."""
    bad = c.bad
    if (
        not bad
        or not c.real
        or not c.seed.when
        or c.changes
        or c.node != c.seed.component
    ):
        return None
    rid = bad.data.get("run_id")
    profile = bad.data.get("data_profile")
    if (
        not isinstance(profile, dict)
        or not isinstance(rid, str)
        or not rid
        or "[" in rid
    ):
        return None
    failures = [
        e
        for e in c.local
        if e.source == "get_run_history"
        and e.status in BAD
        and e.when
        and bad.when <= e.when <= c.seed.when
    ]
    if len(failures) != 1 or c.seed.data.get("failed_jobs", 1) != 1:
        return None
    matches = [
        e
        for e in c.local
        if e.source == "read_logs"
        and e.when
        and bad.when - timedelta(minutes=10) <= e.when <= bad.when
        and e.data.get("run_id") == rid
        and work_scope(e) == work_scope(bad)
        and "sql" in e.data
    ]
    if len(matches) != 1:
        return None
    observation = matches[0]
    fields = observation.data.get("input_fields")
    if (
        not isinstance(fields, list)
        or not fields
        or not all(isinstance(k, str) for k in fields)
    ):
        return None
    gap = _missing_column(observation.data["sql"], profile, fields)
    if not gap:
        return None
    field, func, total = gap
    return Finding(
        Hypothesis(
            id="aggregate_input_gap",
            claim=f"At {c.node}, the failed run had no {field} input. {func} returned NULL, not a usable result.",
            status="confirmed",
            predictions=[
                f"The recorded query reads {field}, absent from the input field inventory.",
                f"The matching failed run counted {total} input rows and zero non-null values for {field}.",
            ],
            evidence=[cite(e.item) for e in (observation, bad, c.seed)],
        ),
        "data correction",
        f"Hold the incomplete result. Confirm the {field} contract with the producer and obtain the missing values from an authoritative source. Do not substitute zero. Require the non-null count to equal the row count before relying on {func}.",
    )
