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


def selftest() -> None:
    """Check read dispatch, masking and persistent denial without external services."""
    with TemporaryDirectory() as d:
        root = Path(d) / "bundle"
        root.mkdir()
        (root / "alert.json").write_text('{"token":"test-value"}')
        gateway = Gateway(FileBundle(root), Path(d) / "out", "test")
        if (
            "test-value" in gateway.call("list_alerts")[0].excerpt
            or not mask("token=test-value")[1]
        ):
            raise RuntimeError("masking failed")
        try:
            gateway.call("restart")
        except PermissionError:
            if not json.loads(gateway.audit.read_text()):
                raise RuntimeError("audit missing")
        else:
            raise RuntimeError("gateway allowed restart")
    count = validate_playbooks(ROOT / "playbooks")
    print(f"PASS gateway, audit, masking. Installed playbooks validated: {count}")
