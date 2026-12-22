"""Abstract signatures are retrieval hints only, never causal evidence."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def atomic(path: Path, body: str):
    """Replace a generated artifact without following existing file links."""
    with NamedTemporaryFile(
        mode="w", encoding="utf8", dir=path.parent, delete=False
    ) as f:
        f.write(body)
    Path(f.name).replace(path)


def signature(c, book):
    """Generalize incidents without storing messages or component identifiers."""
    change = c.changes[-1].data if c.changes else {}
    return {
        "failure_class": book.failure_class,
        "component_type": str(c.first.data.get("component_type", "unknown")),
        "change_type": str(change.get("kind", "unknown")),
        "symptom_pattern": str(c.alerts[0].data.get("category", "unknown")),
    }


def remember(folder, incident_id, key):
    """Save a local lookup record and a human-reviewable proposal."""
    entry = {"incident_id": incident_id, "signature": key}
    atomic(folder / "signature.json", json.dumps(entry, indent=2))
    proposals = folder / "proposals"
    if proposals.is_symlink() or proposals.resolve() != proposals:
        raise ValueError("unsafe proposal directory")
    proposals.mkdir(exist_ok=True)
    atomic(
        proposals / "signature.json",
        json.dumps(dict(status="PROPOSED", **entry), indent=2),
    )


def extras(folder, p, key):
    """Local artifacts only. The card is never transmitted."""
    similarities = [
        {
            "evidence": eid,
            "why": "Exact match on " + ", ".join(key.keys()),
            "signature": key,
        }
        for eid in p.investigation.similar_past_incidents
    ]
    atomic(folder / "similarities.json", json.dumps(similarities, indent=2))
    card = {
        "text": p.incident_id,
        "blocks": [
            {
                "type": "section",
                "text": {
                    "type": "plain_text",
                    "text": (
                        f"{p.detection.severity} · {p.incident_id} · {p.summary.where}\n"
                        f"{p.summary.why}\n"
                        f"{p.remediation.label} · {p.remediation.proposed_patch}"
                    )[:2900],
                },
            }
        ],
    }
    atomic(folder / "slack-card.json", json.dumps(card, indent=2))
    suggestion = {
        "state": "PROPOSED",
        "requires_human_merge": True,
        "failure_class": p.detection.failure_class,
        "review": p.root_cause.next_best_checks,
        "observed_templates": p.investigation.new_log_templates[:8],
        "checks": [r for r in p.diagnostics if r["outcome"] is True],
        "evidence": p.detection.grouped_alerts,
    }
    atomic(folder / "proposals" / "playbook.json", json.dumps(suggestion, indent=2))
