"""Grade finished isolated runs. This command never starts an investigation."""

import argparse
import json
from collections import Counter
from pathlib import Path

from core.export import export_report
from core.models import Package

from .blind_score import grade


def score(folder: Path) -> str:
    labels = json.loads(Path(__file__).with_name("blind_truth.json").read_bytes())
    rows = []
    totals = Counter()
    models = set()
    for name, expected in sorted(labels.items()):
        case = folder / name
        data = json.loads(export_report(case))
        p = Package.model_validate(data["package"])
        steps = data["trace"]["steps"]
        if (
            p.incident_id != name
            or not steps[0].get("isolated")
            or p.usage.inference != "completed"
            or p.usage.cache_hits
            or not data["responses"]
            or p.investigation.similar_past_incidents
            or any(s.get("tool") == "search_past_incidents" for s in steps)
            or p.remediation.applied
            or (case / "decision.json").exists()
            or data != json.loads((case / "report.json").read_bytes())
        ):
            raise ValueError(
                f"{name}: expected a complete, isolated, pending investigation"
            )
        models.add((p.usage.model_version, p.usage.digest))
        totals.update(
            input=p.usage.tokens_in,
            output=p.usage.tokens_out,
            tools=p.usage.tool_calls,
            replies=len(data["responses"]),
        )
        result = grade(p, expected)
        rows.append((name, expected["class"], p.detection.failure_class, result))
    if len(models) != 1:
        raise ValueError("Expected one model and digest for the cohort")
    model, digest = models.pop()
    lines = [
        "# Isolated incident regression",
        "",
        (
            f"{len(rows)} known synthetic cases across {len({row[1] for row in rows})} families. "
            "One run per case, no response cache, no history reads, no human decisions or applied changes."
        ),
        f"Model: `{model}` (`{digest}`).",
        "",
        (
            f"Usage: {totals['input']:,} input tokens, {totals['output']:,} output tokens, "
            f"{totals['tools']} read calls and {totals['replies']} recorded replies."
        ),
        "",
        "| Check | Matched / applicable |",
        "| --- | ---: |",
    ]
    metrics = {
        "class": "Failure family",
        "first": "First affected component",
        "cause": "Cause terms + family + component",
        "abstention": "Decision to attribute or abstain",
        "remedy": "Remedy type",
    }
    for key, label in metrics.items():
        values = [r[key] for *_, r in rows if r[key] is not None]
        lines.append(f"| {label} | {sum(values)}/{len(values)} |")
    lines += [
        "",
        (
            "The [grader](../../blind_score.py) checks reference terms, not semantic correctness. "
            "Cause excludes expected abstentions. A matching remedy type does not validate the fix. "
            "These cases informed development and are not a held-out benchmark."
        ),
        "",
        "| Case | Expected | Reported | Unmatched checks |",
        "| --- | --- | --- | --- |",
    ]
    for name, expected, actual, result in rows:
        missed = ", ".join(key for key in metrics if result[key] is False)
        lines.append(f"| {name} | {expected} | {actual} | {missed or '-'} |")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(score(parser.parse_args().folder))
