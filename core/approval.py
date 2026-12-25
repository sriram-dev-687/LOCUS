"""Derive a portable human review from a validated, immutable investigation."""

from hashlib import sha256

from .correlate import Correlation, event
from .models import Package
from .reconciliation import reconcile
from .verifier import target_supported

REVIEWS = {
    "aligned": "The model found the plan consistent with the observations. This is not a recovery test.",
    "wrong_target": "The proposed target was not supported. The change was withheld.",
    "missing_safeguard": "A recovery safeguard needs review. The change was withheld.",
    "insufficient": "Insufficient support for the proposal. The change was withheld.",
    "unavailable": "The plan review was unavailable. The change was withheld.",
}


def projection(p, clean):
    """Recompute from ledger entries, never from a model claim or prefilled result."""
    if not any(f.get("kind") == "shortfall" for f in p.facts):
        return None
    if not any(
        h.id == "cursor_gap" and h.status == "confirmed"
        for h in p.investigation.hypotheses
    ):
        return None
    events = [
        event(e)
        for e in clean
        if e.source
        in {
            "list_alerts",
            "get_run_history",
            "read_logs",
            "get_metrics",
            "list_changes",
            "list_repo_commits",
        }
    ]
    if not any(e.source == "list_alerts" for e in events):
        return None
    balance = reconcile(Correlation(events, {}))
    if not balance or balance.writer.component != p.summary.where:
        return None
    data = balance.comparisons
    if not data.get("reconstructed_pages_match_all_responses"):
        return None
    time, last = data["page_boundary"]
    next_id = data["next_page_if_both_sort_keys_used"][0]
    return {
        "method": "Rebuild all observed pages, then traverse the same frozen manifest using both order keys.",
        "observed": f"{balance.actual} of {balance.expected} committed. The page ending at ({time}, {last}) skipped tied records.",
        "expected": (
            f"Resume at ID {next_id}. The projection covers {data['projected_distinct_count']} distinct IDs "
            f"in {data['projected_page_count']} pages, each ID exactly once."
        ),
        "limitation": "This tests the ordering rule only. No database, writer or live replay was run. Concurrent arrivals and restart safety still need testing.",
    }


def risk_register(rem, action):
    rows = []
    for risk in rem.risks:
        text = risk.casefold()
        if not action:
            impact = "An unnecessary intervention could disturb current service."
            mitigation = rem.validation_plan[0]
        elif any(term in text for term in ("duplicate", "repeat", "checkpoint")):
            impact = "Incorrect results could be published more than once or omitted."
            mitigation = "Compare source and destination keys and repeat the isolated check; require zero extra or missing keys."
        elif any(term in text for term in ("access", "permission", "privilege")):
            impact = "Access could extend beyond the failing workload."
            mitigation = "Compare effective permissions; reject any unrelated grant."
        elif "could affect" in text:
            impact = "Dependent consumers could receive an unverified result."
            mitigation = rem.validation_plan[-1]
        else:
            impact = f"Recovery at {rem.target} could fail or introduce a regression."
            mitigation = rem.validation_plan[0]
        rows.append(
            {
                "risk": risk,
                "likelihood": "Unknown - no measured frequency",
                "impact": impact,
                "mitigation": mitigation,
            }
        )
    return rows


def build_approval(p: Package, decision=None) -> dict:
    rem = p.remediation
    revision = sha256(p.model_dump_json().encode()).hexdigest()
    if decision and decision.get("revision") != revision:
        raise ValueError("Decision is for a different report")
    flagged = {f.evidence for f in p.security.injection_flags}
    clean = {e.id: e for e in p.evidence if not e.quarantined and e.id not in flagged}
    cited = [r.id for c in p.root_cause.claims for r in c.evidence]
    review = rem.review
    refs = list(
        dict.fromkeys(k for k in (review.evidence if review else cited) if k in clean)
    )
    target = target_supported(rem.target, [clean[k] for k in refs])
    waiting = rem.type == "wait"
    action = rem.type not in {"wait", "escalate"}
    aligned = bool(review and review.verdict == "aligned" and review.reference in refs)
    confirmed = (
        p.detection.assessment == "confirmed" and not p.root_cause.missing_evidence
    )
    supported = (
        action and aligned and target and confirmed and p.usage.inference == "completed"
    )
    readiness = (
        "conditional" if supported else "observe" if waiting else "evidence_required"
    )
    why = (
        REVIEWS[review.verdict]
        if review
        else (
            "Earlier report without a recorded plan review."
            if action
            else "No change submitted for model review."
        )
    )
    checks = [
        {
            "label": "Diagnosis",
            "status": "supported" if confirmed else "review",
            "detail": p.detection.assessment,
        },
        {
            "label": "Change target",
            "status": "matched" if target else "unverified",
            "detail": f"{rem.target} in cited structured records."
            if target
            else "Confirm the target before proposing a change.",
        },
        {
            "label": "Plan review",
            "status": review.verdict if review else "not run",
            "detail": why,
        },
        {
            "label": "Acceptance tests",
            "status": "not run",
            "detail": f"{len(rem.validation_plan)} proposed checks. No production test was performed.",
        },
        {
            "label": "Recovery",
            "status": "conditional" if action else "no change",
            "detail": "Verify restore points and permissions before intervention."
            if action
            else "Preserve current state.",
        },
    ]
    observed = [p.summary.what_broke]
    impact_refs = {}
    for edge in p.causal_edges:
        ids = edge.get("evidence", [])
        if edge.get("proven") is True and ids and all(k in clean for k in ids):
            effect = f"{edge['source']} -> {edge['target']}: {edge['reason']}"
            observed.append(effect)
            impact_refs[effect] = ids
    for fact in p.facts:
        if fact.get("kind") == "shortfall" and fact["old"]:
            effect = f"Completeness: {fact['new']} / {fact['old']} ({100 * fact['new'] / fact['old']:.2f}%)."
            observed.append(effect)
            impact_refs[effect] = fact["evidence"]
    potential = [
        f"Verify downstream output at {node} before relying on it."
        for node in p.investigation.blast_radius.downstream
    ]
    changes = [
        f"{r['field']}: {r['old']} -> {r['new']}"
        for r in p.facts
        if r.get("kind") == "changed" and set(r["evidence"]).intersection(refs)
    ]
    before = "; ".join(changes) or p.summary.why
    assumptions = [*p.root_cause.missing_evidence, *p.ingestion_gaps]
    if review and not aligned:
        assumptions.append(why)
    if not supported:
        assumptions.extend(p.root_cause.next_best_checks)
    if supported:
        assumptions.append(
            f"Confirm ownership, a recoverable baseline for {rem.target} and an isolated validation window."
        )
    alternatives = [
        {
            "option": "Observe without a change",
            "tradeoff": "Avoids intervention risk but an ongoing failure may persist.",
        },
    ]
    if supported:
        alternatives.insert(
            0,
            {
                "option": f"Contain the affected output at {p.summary.where}",
                "tradeoff": "Limits downstream exposure if feasible, but delays delivery and leaves the cause unresolved.",
            },
        )
    else:
        alternatives.insert(
            0,
            {
                "option": "Collect evidence before intervention",
                "tradeoff": "Delays action but avoids changing an unverified target.",
            },
        )
    counter = projection(p, clean.values()) if supported else None
    if counter:
        alternatives.append(
            {
                "option": "Include the previous boundary in a retry",
                "tradeoff": "Can recover tied keys but also repeats the last committed key. Not recommended.",
            }
        )
    record_ids = dict.fromkeys(
        [*refs, *cited, *(k for group in impact_refs.values() for k in group)]
    )
    return {
        "incident_id": p.incident_id,
        "revision": revision,
        "status": "DECISION_RECORDED" if decision else p.status,
        "decision": decision,
        "applied": False,
        "validation_status": "not_performed",
        "readiness": readiness,
        "severity": p.detection.severity,
        "headline": p.summary.what_broke,
        "cause": p.summary.why,
        "diagnosis_support": p.summary.confidence.model_dump(),
        "action": rem.type if not action or supported else "escalate",
        "target": rem.target,
        "before": before,
        "after": rem.proposed_patch
        if not action or supported
        else "Request a verified plan before considering any change.",
        "preview_kind": (
            "Proposed source diff"
            if rem.proposed_patch.startswith("PROPOSED - NOT APPLIED\n---")
            else "Proposed behavior"
        )
        if supported
        else "No change proposed",
        "risks": risk_register(rem, supported),
        "impact": {
            "confirmed": observed,
            "potential": potential,
            "unknown": [
                "Customer count and financial impact are not established by this review."
            ],
        },
        "impact_evidence": impact_refs,
        "validation": rem.validation_plan,
        "rollback": rem.rollback,
        "assumptions": list(dict.fromkeys(assumptions)),
        "alternatives": alternatives,
        "checks": checks,
        "review": why,
        "review_reference": review.reference if review else "",
        "counterfactual": counter,
        "evidence": refs,
        "claims": [c.model_dump(mode="json") for c in p.root_cause.claims],
        "records": [clean[k].model_dump(mode="json") for k in record_ids if k in clean],
        "usage": p.usage.model_dump(mode="json"),
    }
