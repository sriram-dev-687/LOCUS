"""A sibling success and an unrelated query cannot explain a failed partition."""

import json

import pytest

from core.aggregates import aggregate_gap
from core.correlate import Correlation, event
from core.ledger import Ledger
from core.reasoning import _current

SQL = "SELECT count(*) AS n, count(tare) AS present, avg(tare) AS mean FROM scales"


def capture(*, sql=SQL, query_id="a", fields=("weight",), retry="b", n=6):
    ledger = Ledger()
    events = []

    def add(source, **values):
        index = len(events)
        row = {
            "timestamp": f"2026-03-02T14:00:0{index}Z",
            "component": "freight",
            **values,
        }
        events.append(event(ledger.add(source, f"record#{index}", json.dumps(row))))

    add("read_logs", run_id=query_id, partition="a", input_fields=fields, sql=sql)
    add(
        "get_run_history",
        run_id="a",
        partition="a",
        status="failed",
        data_profile={"n": n, "present": 0, "mean": None},
    )
    add("get_run_history", run_id="b", partition=retry, status="success")
    add("list_alerts", status="firing")
    return Correlation(events, {})


def test_sibling_success_does_not_resolve_another_partition():
    c = capture()
    assert c.assessment == "confirmed" and c.bad in _current(c.local, c.seed.when, None)
    finding = aggregate_gap(c)
    assert (
        finding
        and "tare" in finding.hypothesis.claim
        and "AVG" in finding.hypothesis.claim
    )
    assert capture(retry="a").assessment == "recovered"


@pytest.mark.parametrize(
    "change",
    [
        {"query_id": "b"},
        {"fields": ["weight", "tare"]},
        {"n": 0},
        {"sql": SQL + " WHERE tare IS NULL"},
        {"sql": SQL + "; SELECT 1"},
        {"sql": SQL.replace("avg(tare)", "avg(weight)")},
        {"sql": SQL + " GROUP BY weight"},
        {"sql": SQL.replace("count(tare)", "count(distinct tare)")},
    ],
)
def test_ambiguous_aggregate_is_not_proof(change):
    assert aggregate_gap(capture(**change)) is None
