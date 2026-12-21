"""Investigation CLI and offline safety checks."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from connectors.file_bundle import FileBundle

from .gateway import Gateway
from .models import Bundle, Package, Playbook
from .security import mask

ROOT = Path(__file__).resolve().parents[1]


def export_schemas() -> None:
    """Regenerate checked-in wire contracts."""
    folder = ROOT / "schemas"
    folder.mkdir(exist_ok=True)
    for model in (Package, Bundle, Playbook):
        (folder / f"{model.__name__.lower()}.schema.json").write_text(
            json.dumps(model.model_json_schema(), indent=2) + "\n", encoding="utf8"
        )


def validate_playbooks(folder: Path) -> int:
    """Validate each installed playbook and return the actual count."""
    from .playbooks import load

    return len(load(folder))
