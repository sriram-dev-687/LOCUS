"""Three independent, live trials and an offline comparison."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from core.graph import ROOT, run
from tools.replay_run import verify


def measure():
    if os.getenv("LOCUS_RESPONSE_CACHE") or os.getenv("LOCUS_CACHE_ONLY"):
        raise ValueError("Fresh trials require a live endpoint and caching disabled")
    source = ROOT / "incidents/shipment-delay"
    dest = ROOT / "eval/results"
    stats = []
    with TemporaryDirectory() as tmp:
        for trial in range(3):
            out = dest / "demo" if trial == 0 else Path(tmp) / str(trial)
            p = run(source, out)
            if p.usage.cache_hits or p.usage.inference != "completed":
                raise RuntimeError("Live review did not complete")
            stats.append(
                {
                    "seconds": p.usage.duration_sec,
                    "model": p.usage.model_version,
                    "digest": p.usage.digest,
                    "summary": p.summary.model_dump(mode="json"),
                    "impact": p.column_impact,
                }
            )
            print(stats[-1], flush=True)
        hits = verify(source, dest / "demo" / source.name)
        report = {
            "trials": stats,
            "offline_role_calls": hits,
            "stable": all(
                s["summary"] == stats[0]["summary"]
                and s["impact"] == stats[0]["impact"]
                for s in stats
            ),
        }
        (dest / "stability.json").write_text(
            json.dumps(report, indent=2), encoding="utf8"
        )
        print("Stable", report["stable"], "offline hits", hits)


if __name__ == "__main__":
    measure()
