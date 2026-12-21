"""Perturb copies only. Do not modify incident inputs."""

import json
import random
from pathlib import Path

from .fuzzer import write


def mutate(source: Path, dest: Path, seed: int):
    """Rename components, rewrite prose and add unrelated changes and noise."""
    rng = random.Random(seed)
    if dest.exists() or dest.resolve().is_relative_to(source.resolve()):
        raise ValueError("need a fresh sibling directory")
    names = {}

    def visit(row):
        if isinstance(row, list):
            return [visit(r) for r in row]
        if not isinstance(row, dict):
            return row
        result = {k: visit(v) for k, v in row.items()}
        for k in ("component", "service", "table"):
            if k in row:
                result[k] = names.setdefault(
                    row[k], f"node_{rng.randrange(10000, 99999)}"
                )
        if "upstream" in row:
            result["upstream"] = [
                names.setdefault(n, f"node_{rng.randrange(10000, 99999)}")
                for n in row["upstream"]
            ]
        if "message" in row and row.get("level") == "error":
            result["message"] = f"unexpected outcome {rng.randrange(1, 9999)}"
        return result

    for path in sorted(source.rglob("*")):
        if path.is_symlink() or path.resolve() != path.absolute():
            raise ValueError("linked source")
        if not path.is_file():
            continue
        file = dest / path.relative_to(source)
        file.parent.mkdir(exist_ok=True, parents=True)
        if path.suffix not in {".json", ".jsonl"}:
            file.write_bytes(path.read_bytes())
            continue
        text = path.read_text(encoding="utf8")
        lines = path.suffix == ".jsonl"
        data = visit(
            [json.loads(line) for line in text.splitlines() if line]
            if lines
            else json.loads(text)
        )
        if "logs" in file.parts and isinstance(data, list):
            data.extend([{"component": "noise", "message": "healthy"}] * 3)
            rng.shuffle(data)
        if path.name == "change_history.json" and isinstance(data, list):
            data.append(
                {
                    "component": "decoy",
                    "kind": "release",
                    "timestamp": "2026-12-01T09:59:00Z",
                }
            )
        if lines:
            file.write_text("\n".join(json.dumps(x) for x in data), encoding="utf8")
        else:
            write(file, data)
    return names
