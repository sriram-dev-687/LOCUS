"""Cross-stage reasoning with identical downstream symptoms."""

import json
from types import SimpleNamespace

import pytest

from core.correlate import Correlation, event
from core.exploration import compare_observations, evidence_window
from core.graph import run
from core.ledger import Ledger
from core.llm import Advice
from core.reasoning import analyze
from core.reconciliation import reconcile
from core.recovery import recovery_plan
from core.verifier import verify_facts


def delivery():
    ledger = Ledger()

    def record(component, second, status="success", **values):
        tool = "read_logs" if "message" in values else "get_run_history"
        if status == "firing":
            tool = "list_alerts"
        row = {
            "component": component,
            "timestamp": f"2026-05-04T11:30:{second:02d}Z",
            "status": status,
            **values,
        }
        return event(ledger.add(tool, f"{component}.json#{second}", json.dumps(row)))

    def log(second, text):
        return record("copier", second, "info", run_id="task-9", message=text)

    events = [
        record("export", 0, snapshot="day-7", row_count=4),
        record(
            "export",
            0,
            "info",
            message="Snapshot day-7, event times and IDs: 11:01:00=81; 11:02:00=82,85; 11:03:00=91.",
        ),
        log(
            1,
            "SELECT key_id, event_at FROM export WHERE event_at > :cursor ORDER BY event_at, key_id LIMIT 2",
        ),
        log(
            2,
            "day-7 request 1 after=11:00:00Z status=200 ids=[81,82] last_time=11:02:00Z",
        ),
        log(
            3, "day-7 request 2 after=11:02:00Z status=200 ids=[91] last_time=11:03:00Z"
        ),
        log(4, "Received 3, discarded 0, committed 3."),
        record(
            "copier",
            5,
            run_id="task-9",
            snapshot="day-7",
            upstream=["export"],
            rows_written=3,
        ),
        record(
            "control",
            6,
            "failed",
            run_id="check-1",
            snapshot="day-7",
            expected=4,
            observed=3,
            upstream=["copier"],
        ),
        record(
            "control",
            6,
            "error",
            run_id="check-1",
            message="Destination IDs [81,82,91].",
        ),
        record(
            "mail",
            7,
            "blocked",
            run_id="send-2",
            snapshot="day-7",
            upstream=["control"],
        ),
        record("mail", 7, "warn", run_id="send-2", message="Send held by check-1."),
        record("control", 8, "firing", category="quality"),
    ]
    return Correlation(events, {}, ledger.add("get_config", "org", "{}")), ledger


def test_counts_localize_a_successful_writer_and_predict_exact_omissions():
    c, ledger = delivery()
    balance = reconcile(c)
    assert balance.writer.component == "copier"
    assert "85" in balance.finding.hypothesis.claim
    assert "(event_at, key_id)" in balance.finding.proposal
    assert {e.item.id for e in balance.observations} <= {
        r.id for r in evidence_window(c, balance)
    }
    result, gaps = analyze(c, balance)
    assert not gaps
    assert {e["source"] for e in result["causal_edges"] if e["proven"]} == {
        "copier",
        "control",
    }
    source = next(e for e in result["causal_edges"] if e["source"] == "export")
    assert "reported 4" in source["reason"] and not source["proven"]
    assert source["evidence"] == [balance.source.item.id, balance.writer.item.id]
    assert {h.id for h in balance.alternatives()} == {
        "source_shortfall",
        "post_read_loss",
    }
    plan = recovery_plan(
        None, "copier", "copier", "code change", ["control"], balance, False
    )
    assert any("11:02:00" in x and "85" in x for x in plan["validation_plan"])
    assert any("checkpoint" in x for x in plan["rollback"])
    verify_facts(result["facts"], ledger.items)
    with pytest.raises(ValueError):
        verify_facts([{**result["facts"][0], "missing": 2}], ledger.items)


def test_filter_is_not_a_reader_loss_even_with_a_tie():
    c, _ = delivery()
    pages = [e for e in c.events if e.component == "copier" and e.source == "read_logs"]
    pages[0].data["message"] = "Reading all keys"
    pages[2].data["message"] = (
        "day-7 request 2 after=11:02:00Z status=200 ids=[85,91] last_time=11:03:00Z"
    )
    pages[3].data["message"] = (
        "Filter excluded ids=[85]. Received 4, discarded 1, committed 3."
    )
    balance = reconcile(c)
    finding = balance.finding
    assert {h.id for h in balance.alternatives()} == {"source_shortfall", "read_loss"}
    plan = recovery_plan(
        None, "copier", "copier", finding.action, ["control"], balance, False
    )
    assert any("policy owner" in x for x in plan["validation_plan"])
    assert "checkpoint" not in str(plan)
    assert finding.hypothesis.id == "write_filter"
    assert finding.action == "escalate" and "pagination" not in finding.hypothesis.claim
    pages[3].data["message"] = (
        "Filter excluded ids=[82]. Received 4, discarded 1, committed 3."
    )
    assert reconcile(c).finding is None


@pytest.mark.parametrize(
    "fragment,replace",
    [
        ("11:02:00=82,85", "11:02:00=82; 11:02:01=85"),
        ("Snapshot day-7", "Snapshot day-8"),
        ("event_at >", "event_at >="),
        ("Received 3", "Received 4"),
        ("ids=[91]", "ids=[85]"),
        ("Destination IDs [81,82,91]", "Destination IDs [81,82,85]"),
    ],
)
def test_the_same_counts_do_not_prove_the_same_cause(fragment, replace):
    c, _ = delivery()
    for e in c.events:
        if fragment in e.data.get("message", ""):
            e.data["message"] = e.data["message"].replace(fragment, replace)
    balance = reconcile(c)
    assert balance and not balance.finding


def test_unrelated_run_or_snapshot_cannot_supply_proof():
    c, _ = delivery()
    hold = next(e for e in c.events if e.status == "warn")
    hold.data["message"] = "Send held by check-10."
    result, _ = analyze(c, reconcile(c))
    assert not next(e for e in result["causal_edges"] if e["target"] == "mail")[
        "proven"
    ]
    writer = reconcile(c).writer
    writer.data["snapshot"] = "other"
    assert not reconcile(c)


@pytest.mark.parametrize(
    "received,discarded,check",
    [(3, 0, "extraction"), (4, 1, "discard policy"), (4, 0, "conflicting")],
)
def test_structured_stage_totals_guide_investigation_without_query_logs(
    received, discarded, check
):
    c, _ = delivery()
    c.events = [e for e in c.events if e.source != "read_logs"]
    writer = next(e for e in c.events if e.component == "copier")
    writer.data.update(rows_read=received, rows_discarded=discarded)
    balance = reconcile(c)
    assert check in balance.check
    assert balance.finding is None


def test_contradictory_writer_counters_veto_page_inference():
    c, _ = delivery()
    writer = reconcile(c).writer
    writer.data.update(rows_read=4, rows_discarded=1)
    assert reconcile(c).finding is None


def test_model_can_test_new_fields_but_cannot_promote_a_comparison():
    ledger = Ledger()
    window = [
        ledger.add(
            "get_metrics",
            f"metrics#{n}",
            json.dumps(
                {
                    "component": "packing",
                    "timestamp": f"2026-04-01T00:00:0{n}Z",
                    key: value,
                }
            ),
        )
        for n, (key, value) in enumerate([("batch_mass", 81), ("belt_limit", 79)])
    ]

    def ask(role, context, items):
        return Advice(choice="greater", left="0.batch_mass", right="1.belt_limit")

    h = compare_observations(SimpleNamespace(window=window, ask=ask))
    assert (
        h.status == "inconclusive" and "batch_mass" in h.claim and len(h.evidence) == 2
    )


def test_disagreeing_review_cannot_confirm_the_mechanism(monkeypatch, tmp_path):
    c, _ = delivery()
    src = tmp_path / "parcel"
    src.mkdir()
    for role, name in [
        ("get_run_history", "run_history"),
        ("list_alerts", "alert"),
        ("read_logs", "logs"),
    ]:
        (src / f"{name}.json").write_text(
            json.dumps([e.data for e in c.events if e.source == role])
        )
    reviews = []

    def decide(cfg, role, context, items, budget):
        if role == "critic":
            reviews.append(context)
            assert "leader" not in context
            assert any("SELECT key_id" in e.excerpt for e in items)
            return Advice(choice="write_filter", reference=items[0].id)
        assert role not in {"diagnose", "review_plan"}
        return Advice(choice=context["choices"][0])

    monkeypatch.setattr("core.llm.preflight", lambda *a, **k: "test")
    monkeypatch.setattr("core.llm.advise", decide)
    p = run(src, tmp_path / "reports")
    assert len(reviews) == 1
    assert p.summary.where == "copier"
    assert p.summary.why == "Cause unresolved"
    assert p.investigation.hypotheses[0].status == "inconclusive"
    assert any(
        "critic selected pre-write filtering" in gap
        for gap in p.root_cause.missing_evidence
    )
    assert p.remediation.type == "escalate" and not p.remediation.applied
    assert "checkpoint" not in str(p.remediation)
    assert not p.column_impact and "shipments" not in p.model_dump_json()
    assert p.summary.confidence.band == "LOW"
