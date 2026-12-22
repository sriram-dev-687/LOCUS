"""Re-run a saved investigation offline against the original bundle."""

import argparse
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from core.graph import run
from core.models import Package


@contextmanager
def offline(cache, usage):
    env = {
        "LOCUS_CACHE_ONLY": "1",
        "LOCUS_RESPONSE_CACHE": str(cache),
        "LOCUS_REPLAY_DIGEST": usage.digest,
        "LLM_MODEL": usage.model_version,
    }
    old = {key: os.getenv(key) for key in env}
    try:
        os.environ.update(env)
        yield
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def verify(source: Path, folder: Path):
    original = Package.model_validate_json((folder / "package.json").read_bytes())
    replies = json.loads((folder / "responses.json").read_bytes())
    if (
        not replies
        or not original.usage.digest
        or original.usage.inference != "completed"
    ):
        raise ValueError("A complete recorded review is required")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for key, value in replies.items():
            if not re.fullmatch("[0-9a-f]{64}", key):
                raise ValueError("Invalid cache key")
            (root / (key + ".json")).write_text(json.dumps(value), encoding="utf8")
        with offline(root, original.usage):
            checked = run(source, root / "out")
        if checked.usage.inference != "completed" or checked.usage.cache_hits < len(
            replies
        ):
            raise ValueError("Cache miss or incomplete replay")
        for field in (
            "summary",
            "detection",
            "root_cause",
            "investigation",
            "remediation",
            "facts",
            "coverage",
            "column_edges",
            "column_impact",
            "contract_changes",
            "causal_edges",
            "confidence_breakdown",
        ):
            if getattr(checked, field) != getattr(original, field):
                raise ValueError("Replay mismatch in " + field)
        return checked.usage.cache_hits


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    print("Matched with", verify(args.bundle, args.report), "cached role calls")
