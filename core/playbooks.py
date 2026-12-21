"""Load trusted playbooks and match normalized signal phrases."""

import re
from pathlib import Path

import yaml

from .models import Playbook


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
            for h in book.hypothesis_templates:
                for c in h.checks:
                    if not re.fullmatch(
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


def candidates(books, events):
    """Rank normalized structured symptoms without matching free-form instructions."""
    scores = {}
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
            score += sum(
                len(s.split())
                for s in b.signals
                if re.search(r"\b" + re.escape(s.lower()) + r"\b", text)
            )
        if score:
            scores[key] = score
    return sorted(scores, key=lambda k: -scores[k]) or ["unknown"]
