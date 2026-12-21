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


def main() -> None:
    """Run investigations and offline checks."""
    parser = argparse.ArgumentParser(prog="locus")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, arg in [("run", "incident"), ("run-all", "dir"), ("replay", "trace")]:
        commands.add_parser(command).add_argument("--" + arg, required=True, type=Path)
    for name in ("selftest", "validate-playbooks", "export-schemas"):
        commands.add_parser(name)
    commands.add_parser("serve")
    args = parser.parse_args()
    command = args.command
    if command == "selftest":
        selftest()
    elif command == "export-schemas":
        export_schemas()
    elif command == "validate-playbooks":
        count = validate_playbooks(ROOT / "playbooks")
        if not count:
            parser.error("no playbooks installed yet")
        print(f"{count} valid playbooks")
    elif command == "serve":
        import os

        import uvicorn

        uvicorn.run(
            "ui.app:app",
            host="0.0.0.0" if os.getenv("INCIDENT_ROOT") else "127.0.0.1",
            port=8080,
        )
    else:
        from .graph import replay, run

        print(
            "INCIDENT                 CLASS            SEVERITY  CONFIDENCE  TOOLS    TIME"
        )
        paths = (
            [args.trace]
            if command == "replay"
            else [args.incident]
            if command == "run"
            else sorted(p for p in args.dir.iterdir() if p.is_dir())
        )
        for path in paths:
            p = replay(path) if command == "replay" else run(path)
            print(
                f"{p.incident_id:24} {p.detection.failure_class:16} {p.detection.severity:9} {p.summary.confidence.value:<11.2f} {p.usage.tool_calls:<7} {p.usage.duration_sec:.2f}s"
            )


if __name__ == "__main__":
    main()
