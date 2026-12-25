"""Mechanical grounding checks. Semantic entailment requires separate review."""

import json
import re
from collections.abc import Mapping
from hashlib import sha256

from .models import Claim, Evidence


def target_supported(target: str, evidence: list[Evidence]) -> bool:
    """Match a structured target or exact file locator, never a prose substring."""
    if not target or target == "unknown" or "[MASKED]" in target:
        return False
    for item in evidence:
        if item.quarantined:
            continue
        if (
            item.source in {"read_repo_file", "list_repo_files", "read_repo_range"}
            and item.locator.split("#")[0] == target
        ):
            return True
        try:
            data = json.loads(item.excerpt)
        except ValueError:
            continue
        if isinstance(data, dict) and any(
            data.get(k) == target
            for k in ("component", "service", "table", "target", "path")
        ):
            return True
    return False


def verify_claim(claim: Claim, items: Mapping[str, Evidence]) -> None:
    """Fail closed on missing, altered or misquoted evidence."""
    for citation in claim.evidence:
        item = items.get(citation.id)
        if not item or item.id != citation.id or citation.quote not in item.excerpt:
            raise ValueError("missing evidence or unmatched quotation")
        if item.hash != sha256(item.excerpt.encode()).hexdigest():
            raise ValueError("evidence hash mismatch")
    for quote in re.findall(r'["“]([^"”]+)["”]', claim.text):
        if not any(quote in c.quote for c in claim.evidence):
            raise ValueError("unsubstantiated inline quotation")


def verify_facts(rows, items):
    """Recompute typed facts from the two immutable ledger records."""
    for row in rows:
        if row.get("kind") == "shortfall":
            refs = row.get("evidence", [])
            if len(refs) != 3 or any(
                ref not in items
                or items[ref].quarantined
                or items[ref].source != "get_run_history"
                for ref in refs
            ):
                raise ValueError("Missing reconciliation source")
            source, writer, audit = [json.loads(items[ref].excerpt) for ref in refs]
            expected, actual = source.get("row_count"), writer.get("rows_written")
            if not (
                type(expected) is int
                and type(actual) is int
                and expected > actual >= 0
                and source.get("snapshot")
                and source["snapshot"]
                == writer.get("snapshot")
                == audit.get("snapshot")
                and writer.get("upstream") == [source.get("component")]
                and audit.get("upstream") == [writer.get("component")]
                and row.get("field") == "row_count"
                and row.get("old") == audit.get("expected") == expected
                and row.get("new") == audit.get("observed") == actual
                and row.get("missing") == expected - actual
            ):
                raise ValueError("Invalid record balance")
            continue
        if row.get("kind") != "changed" or len(row["evidence"]) != 2:
            raise ValueError("Invalid typed fact")
        root, sep, key = row["field"].partition(".")
        values = []
        for ref in row["evidence"]:
            if ref not in items:
                raise ValueError("Missing comparison source")
            record = json.loads(items[ref].excerpt)
            if root not in record:
                raise ValueError("Unobserved field")
            value = record[root]
            values.append(value.get(key) if sep and isinstance(value, dict) else value)
        if values != [row["old"], row["new"]] or values[0] == values[1]:
            raise ValueError("Invalid comparison")
