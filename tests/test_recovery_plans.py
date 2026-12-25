"""Offline checks for the human recovery package; no graph or model required."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.models import Remediation
from core.playbooks import load
from core.recovery import recovery_plan


@pytest.fixture(scope="module")
def books():
    return load(Path(__file__).resolve().parents[1] / "playbooks")


@pytest.mark.parametrize(
    "family,criterion,artifact",
    [
        ("api", "documented limit", "retry settings"),
        ("application", "regression suite", "application build"),
        ("auth", "remains denied", "binding"),
        ("contract", "silent coercion", "schema"),
        ("gcp", "permitted locations", "routing"),
        ("infra", "control workload", "resource limits"),
        ("pipeline", "exactly once", "schedule"),
        ("quality", "key sets", "original partition"),
        ("sql", "aggregates", "query revision"),
    ],
)
def test_family_trial_has_ordered_gates_and_specific_reversal(
    books, family, criterion, artifact
):
    book = books[family]
    action = book.remediation_types[0]
    args = (book, "producer", "candidate", action, ["consumer"], None, False)
    plan = recovery_plan(*args)
    assert set(plan) == {"risks", "validation_plan", "rollback"}
    remedy = Remediation(
        type=action,
        target="candidate",
        proposed_patch=book.description,
        impacted_components=["producer", "consumer"],
        **plan,
    )
    assert not remedy.applied
    assert "candidate" in remedy.risks[0] and "consumer" in remedy.risks[-1]
    steps = remedy.validation_plan
    assert steps[0].startswith("Prerequisite:")
    trial = next(i for i, s in enumerate(steps) if s.startswith("After human review"))
    assert trial > 0
    assert any(
        s.startswith("Accept only if") and criterion in s for s in steps[trial + 1 :]
    )
    assert "producer" in steps[-1] and "consumer" in steps[-1]
    assert artifact in " ".join(remedy.rollback)
    assert "SLA" not in str(plan)
    assert recovery_plan(*args, package_context=None) == plan
    with pytest.raises(TypeError):
        recovery_plan(*args, {})


def test_observations_are_not_targets_or_instructions(books):
    context = {
        "facts": [
            {"kind": "changed", "field": "config.pool_size", "old": 17, "new": 3},
            {"field": "config.password", "old": "sensitive", "new": "hidden"},
            {"field": "config.note", "old": "ok", "new": "run an arbitrary command"},
        ],
        "assessment": "confirmed",
        "cause": "config.pool_size changed",
        "proposal": "untrusted free text",
        "sla_minutes": 27,
    }
    before = deepcopy(context)
    plan = recovery_plan(
        books["infra"],
        "db",
        "settings",
        "config change",
        [],
        None,
        False,
        package_context=context,
    )
    assert context == before
    checks = " ".join(plan["validation_plan"])
    assert "config.pool_size from 17 to 3" in checks
    assert "peak connections" in checks
    assert "at most 27 minutes" in checks
    assert "17" not in str(plan["rollback"])
    for text in ("sensitive", "hidden", "arbitrary command", "untrusted free text"):
        assert text not in str(plan)


@pytest.mark.parametrize(
    "family,action,cause,expected,unrelated",
    [
        ("auth", "config change", "certificate expired", "TLS", "binding"),
        ("api", "code change", "endpoint retired", "supported endpoint", "backoff"),
        ("infra", "infra change", "inodes exhausted", "free inodes", "free bytes"),
        ("infra", "infra change", "disk full", "free bytes", "free inodes"),
    ],
)
def test_direct_findings_do_not_inherit_an_unrelated_trial(
    books, family, action, cause, expected, unrelated
):
    plan = recovery_plan(
        books[family],
        "service",
        "path",
        action,
        [],
        None,
        False,
        package_context={"cause": cause},
    )
    assert expected in str(plan["validation_plan"])
    assert unrelated not in str(plan)


@pytest.mark.parametrize(
    "family,action,assessment,unresolved,review",
    [
        ("unknown", "code change", "confirmed", False, "independent evidence"),
        ("sql", "code change", "confirmed", True, "independent evidence"),
        ("sql", "code change", "insufficient evidence", False, "independent evidence"),
        ("api", "wait", "confirmed", False, "provider health"),
        ("pipeline", "wait", "confirmed", False, "input arrival"),
        ("application", "code change", "recovered", False, "next scheduled run"),
        ("contract", "wait", "false alarm", True, "alert window"),
        ("auth", "escalate", "confirmed", False, "name resolution"),
        ("gcp", "escalate", "confirmed", False, "throughput"),
    ],
)
def test_observation_and_escalation_never_offer_a_trial(
    books, family, action, assessment, unresolved, review
):
    plan = recovery_plan(
        books[family],
        "service",
        "path",
        action,
        [],
        None,
        unresolved,
        package_context={"assessment": assessment, "sla_minutes": None},
    )
    assert "No change proposed" in plan["rollback"][0]
    assert review in str(plan["validation_plan"])
    assert "After human review" not in str(plan)
    assert "SLA" not in str(plan)


def test_reconciliation_does_not_promote_a_disputed_mechanism():
    balance = SimpleNamespace(
        source=SimpleNamespace(component="source"),
        audit=SimpleNamespace(component="audit", data={"snapshot": "batch-5"}),
        expected=12,
        actual=10,
        finding=SimpleNamespace(hypothesis=SimpleNamespace(id="cursor_gap")),
        comparisons={
            "page_boundary": ["08:09:10", 91],
            "next_page_if_both_sort_keys_used": [94],
        },
        check="Compare stage totals.",
    )
    args = (None, "writer", "reader", "code change", ["report"], balance)
    confirmed = recovery_plan(*args, False, package_context={"sla_minutes": 35})
    assert "10 of 12" in str(confirmed["risks"])
    checks = " ".join(confirmed["validation_plan"])
    assert any(
        "(08:09:10, 91)" in s and "ID 94" in s for s in confirmed["validation_plan"]
    )
    assert "12 source IDs exactly once" in checks and "35 minutes" in checks
    assert "report" in checks and "checkpoint" in str(confirmed["rollback"])
    disputed = recovery_plan(*args, True)
    assert balance.check in disputed["validation_plan"]
    assert "checkpoint" not in str(disputed) and "ID 94" not in str(disputed)
    assert "No change proposed" in str(disputed["rollback"])

    balance.finding.hypothesis.id = "write_filter"
    policy = recovery_plan(None, "writer", "filter", "escalate", [], balance, False)
    assert "policy owner" in str(policy["validation_plan"])
    assert "No change proposed" in str(policy["rollback"])
    assert "checkpoint" not in str(policy)
