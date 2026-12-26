"""Merge operator-selected remote snapshots into a local incident exactly once."""

from pathlib import Path
from time import monotonic
from typing import Annotated

import yaml
from pydantic import Field, TypeAdapter

from .airflow_api import AirflowAPI
from .bigquery_meta import BigQueryMetadata
from .discovery import DiscoveryBundle, normalize
from .git_repo import GitRepository
from .remote import snapshot
from .telemetry import Kubernetes, Marquez, Metrics

Connection = Annotated[
    AirflowAPI | BigQueryMetadata | GitRepository | Metrics | Kubernetes | Marquez,
    Field(discriminator="kind"),
]
PROFILES = TypeAdapter(Annotated[list[Connection], Field(min_length=1, max_length=8)])


def profiles(path: Path):
    if not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("Expected a small operator connection file")
    try:
        return PROFILES.validate_python(yaml.safe_load(path.read_text(encoding="utf8")))
    except (yaml.YAMLError, ValueError, RecursionError):
        raise ValueError(
            "Invalid connection file; check the fields for each kind"
        ) from None


class ConnectedBundle(DiscoveryBundle):
    def __init__(self, source, config):
        if not source.is_dir() or config.resolve().is_relative_to(source.resolve()):
            raise ValueError(
                "Use an incident directory and a separate trusted connections file"
            )
        super().__init__(source)
        self.profiles = profiles(config)

    def _scan(self):
        index = super()._scan()
        deadline = monotonic() + 45
        for number, source in enumerate(self.profiles, 1):
            label = f"{source.kind}/{number}"
            try:
                rows, calls = snapshot(source, deadline)
                entries = [normalize(row, role) for role, row in rows]
            except Exception:  # noqa: BLE001 - isolate third-party transport failures
                # Do not disclose endpoints, error bodies, keys or raw SDK messages.
                self.gaps.append(
                    f"{label}: incomplete read. Check scope, access and limits."
                )
                continue
            for n, (role, row) in enumerate(entries):
                index[role].append((f"{label}.json#{n}", row))
            self.inventory.append(
                {
                    "path": label,
                    "type": "remote",
                    "records": len(entries),
                    "status": "indexed",
                    "requests": calls,
                }
            )
        return index
