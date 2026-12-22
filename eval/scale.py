"""Measure the indexed read boundary on a 50k log and a repeated read."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from connectors.discovery import DiscoveryBundle
from core.gateway import Gateway
from core.graph import ROOT
from integrations.masking import Masker


def measure():
    with TemporaryDirectory() as tmp:
        source = Path(tmp) / "large"
        source.mkdir()
        (source / "alert.json").write_text('{"component":"worker","status":"firing"}')
        (source / "service.log").write_text(
            "2026-10-02T10:30:00Z INFO [worker] batch completed\n" * 49999
            + "2026-10-02T10:31:00Z ERROR [worker] batch failed token=scale-canary\n",
            encoding="utf8",
        )
        start = monotonic()
        connector = DiscoveryBundle(source, max_log_lines=50000)
        gw = Gateway(connector, Path(tmp) / "reports", "scale")
        gw.ledger.masker = Masker({"presidio": True, "detect_secrets": True})
        records = gw.call("read_logs")
        end = monotonic()
        assert len(records) == 50000 and records[-1].locator.endswith("#L50000")
        assert "scale-canary" not in records[-1].excerpt
        assert not gw.ledger.masker.failures
        assert gw.call("read_logs") == records
        return {
            "boundary": "Discovery, gateway, both masking adapters and ledger. Repeated INFO lines plus one distinct error. Excludes graph reasoning and report generation.",
            "records": len(records),
            "first_read_sec": round(end - start, 3),
            "repeat_read_sec": round(monotonic() - end, 3),
            "masking_sec": round(gw.ledger.masker.seconds, 3),
        }


if __name__ == "__main__":
    result = measure()
    print(result)
    (ROOT / "eval/results/scale.json").write_text(
        json.dumps(result, indent=2), encoding="utf8"
    )
