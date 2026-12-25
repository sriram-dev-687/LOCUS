"""Evidence-scoped instructions for the human reviewer, never executable actions."""

import json
import re

from .security import mask


def _comparisons(facts, hints):
    """Show short typed observations, never a patch, raw log or inferred target value."""
    changes = []
    for row in sorted(facts, key=lambda r: str(r.get("field")).lower() not in hints):
        field = row.get("field")
        if (
            row.get("kind", "changed") != "changed"
            or not isinstance(field, str)
            or not re.fullmatch(r"[\w.-]{1,80}", field)
            or not {"old", "new"} <= row.keys()
            or row["old"] == row["new"]
        ):
            continue
        pair = [row["old"], row["new"]]
        if mask(json.dumps({field: pair}))[1]:
            continue
        if all(
            type(v) in (int, float, bool)
            or isinstance(v, str)
            and re.fullmatch(r"[\w.:/%+-]{1,64}", v)
            for v in pair
        ):
            changes.append(f"{field} from {pair[0]} to {pair[1]}")
        else:
            changes.append(field)
        if len(changes) == 4:
            break
    return ", ".join(changes)


def _trial(book, action, hints):
    """A direct finding can require a different trial than the family default."""
    family = book.failure_class
    if family == "api" and action == "code change":
        return (
            "A client migration can misinterpret responses or duplicate requests.",
            [
                "Prerequisite: Confirm the supported endpoint, version and request/response contract with the provider.",
                "After human review and approval: Exercise the proposed client against contract fixtures in isolation.",
                "Accept only if all required fields and status codes match the supported contract and no requests reach a retired route.",
            ],
            ["Restore the saved client build but keep traffic off unsupported routes."],
        )
    if (
        family == "auth"
        and action == "config change"
        and re.search(r"\b(certificate|tls)\b", hints)
    ):
        return (
            "A mismatched certificate chain can block valid peers or weaken identity checks.",
            [
                "Prerequisite: Confirm the expected peer, certificate validity window and approved trust chain.",
                "After human review and approval: Test the proposed certificate in an isolated TLS handshake with positive and negative controls.",
                "Accept only if the intended peer connects and an untrusted peer is rejected with verification enabled.",
            ],
            [
                "Withdraw the candidate certificate. Use only a still-valid approved identity; otherwise keep traffic on hold for the identity owner."
            ],
        )
    if (
        family == "infra"
        and action == "config change"
        and re.search(r"max_connections|pool_size|connection_timeout", hints)
    ):
        return (
            "A larger pool may exhaust the server connection budget; a smaller pool can strand requests.",
            [
                "Prerequisite: Compare the combined connection demand across workers with the server limit and reserved capacity.",
                "After human review and approval: Test the candidate pool and timeout settings with representative concurrency in isolation.",
                "Accept only if all requests complete without connection timeouts and peak connections fit the available budget.",
            ],
            [
                "Restore the saved connection settings and verify pool occupancy against the previous allocation."
            ],
        )
    if family == "infra" and action == "infra change":
        if "inode" in hints:
            capacity = "free inodes for the expected file count"
        elif re.search(r"\b(disk|storage|volume|free bytes)\b", hints):
            capacity = "free bytes for the expected write volume"
        else:
            capacity = None
        if capacity:
            return (
                "A partial write can leave corrupt output; reclaiming space can destroy recovery data.",
                [
                    f"Prerequisite: Verify {capacity} and identify protected data and recovery copies.",
                    "After human review and approval: Test representative writes on an isolated copy of the proposed allocation.",
                    "Accept only if all writes complete without allocation errors, contents match the input and capacity remains for ongoing work.",
                ],
                [
                    "Discard only the isolated trial results. Retain the original volume and verify its contents; do not shrink a live volume."
                ],
            )
    return (
        book.severity_hints.get("risk", "A change could introduce a regression."),
        book.validation_templates,
        book.rollback_templates,
    )


def _observe(family, origin, wait, assessment):
    if wait:
        risk = f"Recovery at {origin} may not persist through the next scheduled run."
        if assessment == "false alarm":
            risk = f"Changing {origin} on a false alarm could disrupt healthy work."
        review = "Compare the alert window with an independent health signal and the next scheduled run."
        if family in {"api", "gcp"}:
            review = "Check provider health and any advertised retry interval. Observe the next scheduled request without forcing a retry."
        elif family == "pipeline":
            review = "Compare input arrival with the cutoff and verify completeness for the next scheduled partition."
    else:
        risk = (
            f"Intervening at {origin} before owner review could compound the incident."
        )
        review = "Compare the first failing observation with the last healthy run and obtain independent evidence for the suspected cause."
        if family == "auth":
            review = "Ask the owner to distinguish name resolution, identity validity and effective access using the failed connection records."
        elif family == "gcp":
            review = "Ask the service owner to compare regional health, measured throughput and the applicable quota for the same window."
    return (
        [risk],
        [
            f"Prerequisite: {review}",
            f"Accept recovery only if a subsequent observation at {origin} shows successful work, expected output and no recurrence of the symptom.",
        ],
        [
            f"No change proposed. Preserve the evidence at {origin}. If the symptom recurs or checks remain inconclusive, escalate to the owner without retrying."
        ],
    )


def _reconcile(balance, origin, unresolved, action):
    snapshot = balance.audit.data["snapshot"]
    audit = balance.audit.component
    risks = [
        f"{origin} wrote {balance.actual} of {balance.expected} expected records for {snapshot}. An unguarded replay could duplicate existing records."
    ]
    checks = [
        f"Prerequisite: Preserve the original {snapshot} output and compare it with the frozen source at {balance.source.component}."
    ]
    mechanism = (
        balance.finding.hypothesis.id if balance.finding and not unresolved else None
    )
    if mechanism == "cursor_gap" and action == "code change":
        boundary, last_id = balance.comparisons["page_boundary"]
        first_id = balance.comparisons["next_page_if_both_sort_keys_used"][0]
        risks.append("A time-only checkpoint can skip tied records or repeat them.")
        checks.extend(
            [
                f"Prerequisite: Save the {origin} reader version and matching checkpoint together.",
                "After human review and approval: Test the two-key cursor in isolation. Repeat the replay on the same output.",
                f"Accept only if the page after ({boundary}, {last_id}) starts with ID {first_id}, a second replay adds no records and {audit} verifies all {balance.expected} source IDs exactly once with no extras.",
            ]
        )
        rollback = [
            f"If validation fails, the reviewer should stop the trial, isolate its output and restore the saved {origin} reader and checkpoint together. Keep {snapshot} unpublished until {audit} passes."
        ]
    else:
        if mechanism == "write_filter":
            risks.append("Bypassing the filter could release prohibited records.")
            checks.append(
                f"Have the policy owner reconcile each excluded ID with the {audit} contract. Do not bypass the filter."
            )
        else:
            checks.append(balance.check)
        checks.append(
            f"Accept only when the owner explains the discrepancy and {audit} verifies the agreed ID set exactly once with no missing or extra IDs."
        )
        rollback = [
            f"No change proposed. Preserve the original {snapshot} and keep publication and replay on hold pending owner review."
        ]
    return risks, checks, rollback


def recovery_plan(
    book,
    origin,
    target,
    action,
    downstream,
    balance,
    unresolved,
    *,
    package_context=None,
):
    """Build an inert review checklist. Approval does not trigger execution."""
    context = package_context or {}
    family = book.failure_class if book else "unknown"
    hints = f"{context.get('cause', '')} {context.get('proposal', '')}".lower()
    assessment = context.get("assessment")
    wait = action == "wait" or assessment in {"false alarm", "recovered"}
    unresolved = unresolved or assessment == "insufficient evidence"
    if balance:
        risks, checks, rollback = _reconcile(
            balance, origin, unresolved or wait, action
        )
    elif unresolved or wait or action == "escalate" or family == "unknown":
        risks, checks, rollback = _observe(family, origin, wait, assessment)
    else:
        risk, trial, restore = _trial(book, action, hints)
        risks = [f"{action.capitalize()} at {target}: {risk}"]
        checks = [
            f"Prerequisite: Record the current state of {target} and a recovery copy before any manual trial for {origin}.",
            *trial,
        ]
        rollback = [
            f"If any check fails, stop the manual trial at {target} and isolate new output from {origin}.",
            *restore,
            f"Verify the restored state against the saved copy before considering release. Escalate if {origin} is still unhealthy.",
        ]

    if not balance:
        changes = _comparisons(context.get("facts", []), hints)
        if changes:
            checks.insert(
                0,
                f"Prerequisite: Review the observed differences at {origin}: {changes}. Confirm relevance before treating any prior value as a recovery target.",
            )
    limit = context.get("sla_minutes")
    if type(limit) is int and limit > 0:
        checks.append(
            f"Accept freshness only if the latest measured delay is at most {limit} minutes under the applicable SLA."
        )
    if downstream:
        dependents = ", ".join(downstream)
        risks.append(f"Unverified output from {origin} could affect {dependents}.")
        checks.append(
            f"After confirming recovery at {origin}, verify {dependents} against the same input window. Require successful completion and no missing or duplicate results."
        )
    return {"risks": risks, "validation_plan": checks, "rollback": rollback}
