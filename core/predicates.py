"""Declarative tri-state predicates. Only trusted playbooks choose operators."""

from datetime import timedelta

REGISTRY = {}


def predicate(func):
    REGISTRY[func.__name__] = func
    return func


def evaluate(name, key, rows, c):
    ids = {r.id for r in rows}
    events = [
        e
        for e in c.local
        if e.item.id in ids and (not c.seed.when or not e.when or e.when <= c.seed.when)
    ]
    try:
        return REGISTRY[name](key, events, c)
    except (ValueError, TypeError, IndexError, KeyError, OverflowError):
        return None, []


def match(events, fn):
    found = [e.item for e in events if fn(e)]
    return (True, found[:12]) if found else (None, [])


def number(value):
    return float(value)


@predicate
def log_matches(k, events, c):
    terms = k.casefold().split("|")
    return match(
        events,
        lambda e: any(t in str(e.data.get("message", "")).casefold() for t in terms),
    )


@predicate
def log_first_seen_after(k, events, c):
    hits = [
        e
        for e in events
        if e.when and k.lower() in str(e.data.get("message", "")).lower()
    ]
    if not hits or not c.changes:
        return None, []
    return hits[0].when > c.changes[-1].when, [hits[0].item, c.changes[-1].item]


@predicate
def metric_threshold(k, events, c):
    field, limit = k.split(">")
    hits = [e for e in events if field in e.data]
    return (
        (number(hits[-1].data[field]) > number(limit), [hits[-1].item])
        if hits
        else (None, [])
    )


@predicate
def metric_trend(k, events, c):
    field, direction = k.split(":")
    hits = [e for e in events if field in e.data and e.when]
    if len(hits) < 2:
        return None, []
    a, b = hits[0], hits[-1]
    delta = number(b.data[field]) - number(a.data[field])
    return (delta > 0 if direction == "up" else delta < 0), [a.item, b.item]


def changed(field, k, c, events):
    pair = c.diff.get(field)
    if (
        not pair
        or not c.good
        or not c.bad
        or not all(r in events for r in [c.good, c.bad])
    ):
        return None, []
    a, b = pair
    if k != "*":
        if (
            not isinstance(a, dict)
            or not isinstance(b, dict)
            or k not in a.keys() | b.keys()
        ):
            return None, []
        a, b = a.get(k), b.get(k)
    return a != b, [c.good.item, c.bad.item]


@predicate
def config_key_changed(k, events, c):
    return changed("config", k, c, events)


@predicate
def schema_field_changed(k, events, c):
    return changed("schema", k, c, events)


@predicate
def config_value(k, events, c):
    key, value = k.split("=", 1)
    return match(
        events,
        lambda e: (
            isinstance(e.data.get("config"), dict)
            and str(e.data["config"].get(key)) == value
        ),
    )


@predicate
def count_over_window(k, events, c):
    term, count, seconds = k.split(":")
    hits = [e for e in events if e.when and term.lower() in e.item.excerpt.lower()]
    if not hits or int(count) < 1:
        return None, []
    start = 0
    for j, e in enumerate(hits):
        while start < j and e.when - hits[start].when > timedelta(seconds=int(seconds)):
            start += 1
        if j - start + 1 >= int(count):
            return True, [x.item for x in hits[start : j + 1][:12]]
    return False, [hits[0].item, hits[-1].item]


@predicate
def status_code(k, events, c):
    return match(events, lambda e: str(e.data.get("status_code", "")) in k.split("|"))


@predicate
def value_absent(k, events, c):
    return match(events, lambda e: k in e.data and e.data[k] in (None, "", []))


@predicate
def contract_breaking(k, events, c):
    refs = [
        v
        for v in getattr(c, "contracts", [])
        if v["severity"] == "breaking" and (k == "*" or v["path"].split(".")[-1] == k)
    ]
    return (True, [c.derived[r] for r in refs[0]["evidence"]]) if refs else (None, [])


@predicate
def code_references(k, events, c):
    matches = [
        r
        for r in getattr(c, "code", [])
        if k in ("*", r["function"]) and r.get("commit")
    ]
    return (
        (True, [c.derived[r] for r in matches[0]["evidence"]])
        if matches
        else (None, [])
    )


@predicate
def exception_type(k, events, c):
    return match(
        events,
        lambda e: e.data.get("exception_type") and k in ("*", e.data["exception_type"]),
    )


@predicate
def time_order(k, events, c):
    a, b = k.split("<")
    left = [e for e in events if e.when and e.status == a]
    right = [e for e in events if e.when and e.status == b]
    if not left or not right:
        return None, []
    return left[0].when < right[-1].when, [left[0].item, right[-1].item]


@predicate
def no_change_in_window(k, events, c):
    # Absence of a file never proves a negative. Require an explicit audit coverage record.
    coverage = [
        e
        for e in events
        if e.data.get("complete_window") is True
        and e.when
        and c.seed.when
        and e.when <= c.seed.when
    ]
    if not coverage:
        return None, []
    changes = [
        e for e in c.changes if e.data.get("kind") and (k == "*" or e.data["kind"] == k)
    ]
    return not changes, [coverage[-1].item, *[e.item for e in changes[:1]]]


def signals(book, c, read):
    checks = []
    for rule in book.diagnostics:
        op, _, key = rule.expect.partition(":")
        ok, items = evaluate(op, key, read(rule.tool, **rule.args_template), c)
        checks.append(
            {"predicate": rule.expect, "outcome": ok, "evidence": [e.id for e in items]}
        )
    return checks
