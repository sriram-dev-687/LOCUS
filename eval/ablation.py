"""Compare identical inputs with one switch disabled per arm."""

import statistics
from pathlib import Path

import yaml

from core.graph import ROOT

from . import blind_score, scorecard


def compare(dest: Path):
    flags = yaml.safe_load((ROOT / "config.yaml").read_text())["integrations"]
    lines = [
        "# Single integration ablations",
        "",
        "One pass per original and mutated input. Cache hits replay validated Ollama replies. MCP changes external access only. These datasets do not exercise every feature. The absolute values below can be compared with the first row.",
        "",
        "|Disabled|Seeded class|Seeded cause|Leaks|Blind class|Blind cause|Edge recall|Evidence|Upstream|Remedy|Brier|",
        "|---|" + "---:|" * 10,
    ]
    for name in ["none", *flags]:
        disabled = [] if name == "none" else [name]
        folder = dest / name

        def mean(rows, key):
            values = [r[key] for r in rows if r[key] is not None]
            return f"{statistics.mean(values):.3f}" if values else "—"

        a = scorecard.evaluate(folder, 1, disabled)
        b = blind_score.evaluate(folder, 1, True, disabled)
        values = [
            name,
            mean(a, "classification"),
            mean(a, "root"),
            str(sum(r["leaks"] for r in a)),
        ]
        values.extend(
            mean(b, m)
            for m in (
                "class",
                "cause",
                "edges",
                "evidence",
                "upstream",
                "remedy",
                "brier",
            )
        )
        lines.append("|" + "|".join(values) + "|")
        (dest / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf8")


if __name__ == "__main__":
    compare(ROOT / "eval/results/ablation")
