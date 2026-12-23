"""Evidence-scoped instructions for the human reviewer, never executable actions."""


def recovery_plan(book, origin, target, action, downstream, balance, unresolved):
    dependents = ", ".join(downstream[:5])
    risks = []
    checks = []
    rollback = []
    if dependents:
        risks.append(
            f"Releasing an unverified result from {origin} could affect {dependents}."
        )
    if balance:
        snapshot = balance.audit.data["snapshot"]
        audit = balance.audit.component
        risks.append(
            f"Reprocessing {snapshot} without duplicate protection could repeat previously written records."
        )
        checks.append(
            f"Compare {snapshot} against the frozen source at {balance.source.component}. "
            f"Verify {balance.expected} distinct source IDs exactly once and no extra IDs before releasing downstream jobs."
        )
        if unresolved:
            checks.insert(0, balance.check)
        elif balance.finding and balance.finding.hypothesis.id == "cursor_gap":
            boundary, last_id = balance.comparisons["page_boundary"]
            first_id = balance.comparisons["next_page_if_both_sort_keys_used"][0]
            risks.append(
                "Reusing a time-only checkpoint can skip tied records; an inclusive retry can repeat them."
            )
            checks.insert(
                0,
                f"In isolation, resume after ({boundary}, {last_id}). Verify that the next page starts with ID {first_id} and a second replay adds no duplicates.",
            )
            rollback.append(
                f"If a reviewed change fails, stop the replay and restore the saved {origin} reader version and its matching checkpoint together."
            )
        elif balance.finding and balance.finding.hypothesis.id == "write_filter":
            risks.append(
                "Bypassing an intentional exclusion could release records that policy prohibits."
            )
            checks.insert(
                0,
                "Have the policy owner verify each exclusion against the intended output before any replay. Resolve any mismatch with the audit contract first.",
            )
            rollback.append(
                f"If a reviewed policy change fails, restore the previous {origin} filter and quarantine the replay output."
            )
        if unresolved:
            rollback.append(
                f"No change proposed. Keep {snapshot} isolated until the discrepancy is explained."
            )
        else:
            rollback.append(
                f"Preserve the original {snapshot} output before any approved replay. If validation fails, isolate the new output and keep publication on hold until {audit} passes."
            )
        return {"risks": risks, "validation_plan": checks, "rollback": rollback}

    if unresolved or action == "wait":
        risks.append(
            f"Acting on an unverified cause at {origin} could introduce a second failure."
        )
        checks.append(
            f"Confirm current status at {origin} and compare it with the last known healthy run before intervention."
        )
        rollback.append(
            "No change proposed. Preserve the current state and evidence for owner review."
        )
    else:
        risks.append(book.severity_hints.get("risk", f"Regression at {origin}"))
        checks.extend(book.validation_templates)
        rollback.append(
            f"Before intervention, preserve the current state of {target}. If checks fail, stop the rollout and isolate any new output from {origin}."
        )
        rollback.extend(book.rollback_templates)
    if dependents:
        checks.append(
            f"Confirm recovery at {origin} before verifying dependent work at {dependents}."
        )
    return {"risks": risks, "validation_plan": checks, "rollback": rollback}
