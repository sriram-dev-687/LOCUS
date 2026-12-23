"""Load trusted playbooks and match normalized signal phrases."""

import re
from pathlib import Path

import yaml

from .models import Playbook
from .predicates import REGISTRY


def load(folder: Path) -> dict[str, Playbook]:
    """Fail before investigation on invalid checks or ambiguous class names."""
    books = {}
    for file in sorted(folder.glob("*.yaml")):
        try:
            book = Playbook.model_validate(
                yaml.safe_load(file.read_text(encoding="utf8"))
            )
            if book.failure_class in books:
                raise ValueError("duplicate class")
            if any(
                rule.expect.partition(":")[0] not in REGISTRY
                for rule in book.diagnostics
            ):
                raise ValueError("unsupported diagnostic")
            for h in book.hypothesis_templates:
                for c in h.checks:
                    if c.expect.partition(":")[0] not in REGISTRY and not re.fullmatch(
                        r"upstream|(?:diff|change|category|metric|contains):.+",
                        c.expect,
                    ):
                        raise ValueError("unsupported predicate")
            books[book.failure_class] = book
        except (ValueError, yaml.YAMLError) as exc:
            raise ValueError(f"{file.name} - {exc}") from None
    if "unknown" not in books:
        raise ValueError("missing fallback")
    return books


def candidates(books, events, correlation=None):
    """Rank normalized structured symptoms without matching free-form instructions."""
    scores = {}
    refs = {}
    corroborated = set()
    for key, b in books.items():
        score = 0
        for e in events:
            text = (
                " ".join(
                    str(e.data.get(k, ""))
                    for k in (
                        "category",
                        "signal",
                        "symptom",
                        "error_type",
                        "component_type",
                    )
                )
                .lower()
                .replace("_", " ")
                .replace("-", " ")
            )
            before = score
            score += sum(
                len(s.split())
                for s in b.signals
                if re.search(r"\b" + re.escape(s.lower()) + r"\b", text)
            )
            if (
                before == score
                and e.source == "read_logs"
                and e.status in {"error", "failed", "critical"}
            ):
                prose = str(e.data.get("message", "")).lower()
                if any(
                    re.search(r"\b" + re.escape(signal.lower()) + r"\b", prose)
                    for signal in b.signals
                ):
                    score += 1
            if score > before:
                refs.setdefault(key, []).append(e.item.id)
        if correlation:
            matched = set()
            # Nominate classes using installed predicates, including user-defined playbooks.
            for rule in b.hypothesis_templates[0].checks:
                op, _, key_name = rule.expect.partition(":")
                if key_name == "any":
                    continue
                if op == "diff" and key_name in correlation.diff:
                    old, new = correlation.diff[key_name]
                    if old != new:
                        score += 3
                        refs.setdefault(key, []).extend(
                            [correlation.good.item.id, correlation.bad.item.id]
                        )
                        matched.add(op)
                if op == "change" and any(
                    e.data.get("kind") in key_name.split("|")
                    for e in correlation.changes
                ):
                    refs.setdefault(key, []).extend(
                        e.item.id
                        for e in correlation.changes
                        if e.data.get("kind") in key_name.split("|")
                    )
                    score += 2
                    matched.add(op)
            if matched == {"change", "diff"}:
                corroborated.add(key)
        if score:
            scores[key] = score
    if correlation:
        correlation.candidates = [
            {
                "class": k,
                "score": scores[k],
                "evidence": list(dict.fromkeys(refs.get(k, [])))[:8],
            }
            for k in sorted(scores, key=lambda k: (-scores[k], k))[:3]
        ]
    ranking = sorted(corroborated or scores, key=lambda k: (-scores[k], k))
    if correlation and not corroborated:
        category = (
            str(correlation.seed.data.get("category", "")).casefold().replace("_", " ")
        )
        explicit = [
            k
            for k in ranking
            if re.search(r"\b" + re.escape(k) + r"\b", category)
            or category in books[k].signals
        ]
        if len(explicit) == 1 and scores[explicit[0]] >= scores[ranking[0]]:
            return explicit
    if corroborated:
        ranking = [k for k in ranking if scores[k] == scores[ranking[0]]]
    return ranking[:3] or ["unknown"]
