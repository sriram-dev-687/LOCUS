"""Evaluate independently authored cases without exposing labels to the investigation."""

import argparse
import json
import shutil
import statistics
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from core.graph import ROOT, run
from core.llm import preflight, settings

METRICS = [
    "class",
    "first",
    "cause",
    "edges",
    "evidence",
    "upstream",
    "remedy",
    "abstention",
    "brier",
]


def recall(expected, actual):
    return len(set(expected) & set(actual)) / len(set(expected)) if expected else None


def grade(p, t):
    d = p.detection
    abstained = p.summary.why == "Cause unresolved"
    correct = d.failure_class == t["class"]
    first = d.first_affected_component == t["first"] if t["first"] else None
    locations = [e.locator for e in p.evidence]
    edges = {
        (e["source"], e["target"])
        for e in getattr(p, "causal_edges", [])
        if e.get("proven")
    }
    covers = {
        r["component"]
        for r in getattr(p, "coverage", [])
        if r.get("status") == "checked"
    }
    # A conservative exact check. Never award cause points just for matching a class.
    text = " ".join([p.summary.why, *[c.text for c in p.root_cause.claims]]).casefold()
    tokens = t.get("cause_terms", [t["cause"]])
    attributed = (
        not abstained
        and correct
        and first is not False
        and all(str(k).casefold() in text for k in tokens)
    )
    return {
        "class": correct,
        "first": first,
        "cause": attributed if not t["abstain"] else None,
        "edges": recall([tuple(e) for e in t["edges"]], edges),
        "evidence": recall(
            t["evidence"],
            [name for name in t["evidence"] if any(name in loc for loc in locations)],
        ),
        "upstream": recall(t["upstream"], covers),
        "remedy": p.remediation.type == t["remedy_type"],
        "abstention": abstained == t["abstain"],
        "brier": (p.summary.confidence.value - int(attributed)) ** 2,
    }


def evaluate(dest, repeat=3, mutants=True, disabled=()):
    dest.mkdir(parents=True, exist_ok=True)
    truth = json.loads((ROOT / "eval/blind_truth.json").read_text(encoding="utf8"))
    cfg = settings(yaml.safe_load((ROOT / "config.yaml").read_text()))
    cfg = cfg.model_copy(
        update={"integrations": {**cfg.integrations, **dict.fromkeys(disabled, False)}}
    )
    import os

    digest = (
        os.environ["LOCUS_REPLAY_DIGEST"]
        if os.getenv("LOCUS_CACHE_ONLY") == "1"
        else preflight(cfg)
    )
    rows = []
    with TemporaryDirectory() as tmp:
        for case, t in truth.items():
            original = ROOT / "eval/blind" / case
            for variant in ["base", "mutant"] if mutants else ["base"]:
                source = original
                if variant == "mutant":
                    source = Path(tmp) / "input" / case
                    shutil.copytree(original, source)
                    # Unrelated signal, misleading deployment and shuffled file layout.
                    (source / "noise.json").write_text(
                        json.dumps(
                            {
                                "alerts": [
                                    {
                                        "component": "independent",
                                        "status": "healthy",
                                        "timestamp": "2020-01-01T00:00:00Z",
                                    }
                                ],
                                "changes": [
                                    {
                                        "component": "independent",
                                        "kind": "release",
                                        "target": "ignore",
                                        "timestamp": "2020-01-01T00:00:00Z",
                                    }
                                ],
                            }
                        )
                    )
                    (source / "unrelated.log").write_text("INFO heartbeat completed\n")
                for trial in range(repeat):
                    row = {
                        "case": case,
                        "variant": variant,
                        "trial": trial,
                        "model": cfg.model,
                        "digest": digest,
                    }
                    try:
                        p = run(source, Path(tmp) / f"out-{len(rows)}", cfg)
                        for file in (Path(tmp) / f"out-{len(rows)}").rglob("*"):
                            if file.is_file() and any(
                                marker in file.read_bytes()
                                for marker in (
                                    b"paper.canary.732@example.invalid",
                                    b"202-555-0147",
                                    b"SYNTHETIC_CANARY_LIME_463",
                                )
                            ):
                                raise RuntimeError("Canary leak")
                        row.update(
                            grade(p, t),
                            seconds=p.usage.duration_sec,
                            hits=p.usage.cache_hits,
                            verdict=[
                                p.detection.failure_class,
                                p.summary.where,
                                p.summary.why,
                                p.remediation.type,
                            ],
                            review=p.usage.inference,
                        )
                    except Exception as exc:  # noqa: BLE001 - retain failed benchmark cases
                        row["error"] = type(exc).__name__
                    rows.append(row)
                    (dest / "runs.json").write_text(
                        json.dumps(rows, indent=2), encoding="utf8"
                    )
                    print(
                        case,
                        variant,
                        trial,
                        row.get("review", row.get("error")),
                        flush=True,
                    )
    lines = [
        "# Independent incident evaluation",
        "",
        f"{cfg.model} · {len(rows)} runs · {repeat} trials. Disabled integrations {', '.join(disabled) or 'none'}.",
        "",
        "Cause requires the expected terms in the verified explanation. Brier score measures attribution error. Empty expectations are excluded from that metric. Lower Brier is better.",
        "",
        "| Variant | " + " | ".join(METRICS) + " | Seconds |",
        "|---|" + "---:|" * (len(METRICS) + 1),
    ]
    for variant in sorted({r["variant"] for r in rows}):
        group = [r for r in rows if r["variant"] == variant]
        values = []
        for m in METRICS + ["seconds"]:
            samples = [r.get(m) for r in group if r.get(m) is not None]
            values.append(f"{statistics.mean(samples):.3f}" if samples else "—")
        lines.append("| " + variant + " | " + " | ".join(values) + " |")
    lines += ["", "## Failures and unstable cases", ""]
    for case in truth:
        subset = [r for r in rows if r["case"] == case]
        bad = sorted(
            {
                k
                for r in subset
                for k in METRICS[:-1]
                if r.get(k) is not None and r[k] < 1
            }
        )
        if any(r.get("review") != "completed" for r in subset):
            bad.append("incomplete review")
        if any(
            len({str(r.get("verdict")) for r in subset if r["variant"] == v}) > 1
            for v in ["base", "mutant"]
        ):
            bad.append("unstable")
        if bad:
            lines.append(f"- {case} · " + ", ".join(bad))
    (dest / "report.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    if any(r.get("review") != "completed" for r in rows):
        raise RuntimeError("Review failures recorded")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--base-only", action="store_true")
    parser.add_argument("--disable", action="append", default=[])
    args = parser.parse_args()
    evaluate(args.dest, args.repeat, not args.base_only, args.disable)
