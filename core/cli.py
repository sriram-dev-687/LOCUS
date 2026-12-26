"""Investigation CLI and offline safety checks."""

import argparse
import json
import os
from datetime import datetime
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
    import yaml

    from .llm import preflight, settings

    cfg = settings(yaml.safe_load((ROOT / "config.yaml").read_text()))
    digest = preflight(cfg)
    print(
        f"PASS {cfg.provider} structured output and canary; configured context {cfg.num_ctx} for {cfg.model} {digest[:12]}"
    )
    count = validate_playbooks(ROOT / "playbooks")
    print(f"PASS gateway, audit, masking. Installed playbooks validated: {count}")


def main() -> None:
    """Run investigations and offline checks."""
    parser = argparse.ArgumentParser(prog="locus")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, arg in [("run", "incident"), ("run-all", "dir"), ("replay", "trace")]:
        sub = commands.add_parser(command)
        sub.add_argument("--" + arg, required=True, type=Path)
        if command != "replay":
            if command == "run":
                sub.add_argument(
                    "--connections",
                    type=Path,
                    help="Trusted read-only YAML profiles outside the incident (implies --isolated)",
                )
            sub.add_argument("--out", type=Path, default=ROOT / "out")
            sub.add_argument(
                "--isolated",
                action="store_true",
                help="No history, cached replies or report replacement",
            )
    for name in ("selftest", "validate-playbooks", "export-schemas"):
        commands.add_parser(name)
    commands.add_parser("serve")
    mcp = commands.add_parser("mcp")
    mcp.add_argument(
        "--transport", choices=("stdio", "streamable-http", "sse"), default="stdio"
    )
    mcp.add_argument("--port", type=int, default=8091)
    bridge = commands.add_parser("bridge")
    bridge.add_argument("--port", type=int, default=8092)
    slack = commands.add_parser(
        "slack", help="Configure or serve signed Slack decisions"
    )
    slack.add_argument("--port", type=int, default=8093)
    options = slack.add_mutually_exclusive_group()
    options.add_argument(
        "--setup-notifications",
        action="store_true",
        help="Enable automatic plain Slack notices for new website reports",
    )
    options.add_argument(
        "--setup",
        action="store_true",
        help="Save local Slack settings with hidden credential prompts",
    )
    options.add_argument(
        "--check",
        action="store_true",
        help="Check Slack settings offline without printing secrets",
    )
    commands.add_parser("agent").add_argument("--port", type=int, default=8094)
    notify = commands.add_parser(
        "notify", help="Preview a review card; delivery requires --send"
    )
    notify.add_argument("channel", choices=("slack", "teams"))
    notify.add_argument("incident_id")
    notify.add_argument("--interactive", action="store_true")
    notify.add_argument("--send", action="store_true")
    commands.add_parser("check-connections").add_argument("file", type=Path)
    commands.add_parser("fetch").add_argument("--case", required=True)
    cloud = commands.add_parser(
        "gcp", help="Add a bounded Cloud Run log read to an incident directory"
    )
    cloud.add_argument("--incident", required=True, type=Path)
    cloud.add_argument("--project", required=True)
    cloud.add_argument("--region", required=True)
    cloud.add_argument("--service", required=True)
    cloud.add_argument("--until", type=datetime.fromisoformat, required=True)
    cloud.add_argument("--minutes", type=int, default=10)
    cloud.add_argument("--out", type=Path, default=ROOT / "out")
    args = parser.parse_args()
    command = args.command
    if command == "slack" or (command == "notify" and args.channel == "slack"):
        from integrations import slack_config

        try:
            if command == "slack":
                if args.setup or args.setup_notifications:
                    slack_config.setup(notifications=args.setup_notifications)
                    return
                if args.check:
                    slack_config.load(slack_config.FIELDS)
                    slack_config.check(os.environ)
                    mode = (
                        "automatic notifications only"
                        if os.getenv(slack_config.AUTO) == "1"
                        else "interactive review"
                    )
                    print(
                        f"Slack settings valid offline: {mode}. Live delivery not tested."
                    )
                    return
                slack_config.load(slack_config.CALLBACK)
                if not all(os.getenv(key) for key in slack_config.CALLBACK):
                    parser.error("Missing Slack callback settings. Run slack --setup.")
            else:
                keys = []
                if args.interactive:
                    keys.append(slack_config.REVIEW)
                if args.send:
                    keys.append(slack_config.WEBHOOK)
                slack_config.load(keys)
                if not all(os.getenv(key) for key in keys):
                    parser.error(
                        "Missing Slack settings. Run slack --setup-notifications for plain notifications or slack --setup for buttons."
                    )
        except (OSError, UnicodeError, EOFError):
            parser.error("Could not read input or save local Slack settings.")
        except ValueError as exc:
            parser.error(str(exc))
    if command == "check-connections":
        from connectors.connections import profiles

        try:
            print(
                "Validated (no network):",
                ", ".join(p.kind for p in profiles(args.file)),
            )
        except (OSError, ValueError):
            parser.error("Check file access and the connection profile fields")
    elif command == "notify":
        from integrations.review_bus import notify as deliver

        print(deliver(args.incident_id, args.channel, args.send, args.interactive))
    elif command in {"bridge", "agent", "slack"} or (
        command == "mcp" and args.transport != "stdio"
    ):
        import uvicorn

        from integrations import event_bridge, mcp_server, review_bus

        services = {
            "bridge": event_bridge.http_app,
            "agent": review_bus.agent_app,
            "slack": review_bus.slack_app,
        }
        app = (
            mcp_server.http_app(args.transport)
            if command == "mcp"
            else services[command]()
        )
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
    elif command == "mcp":
        from integrations.mcp_server import server

        server().run(transport="stdio")
    elif command == "gcp":
        from connectors.gcp_logging import GCPLogging, window

        from .graph import run

        if not args.incident.is_dir():
            parser.error("Provide a directory with an alert and supporting records")
        query = window(
            args.project, args.region, args.service, args.until, args.minutes
        )
        result = run(
            args.incident,
            args.out,
            connector=GCPLogging(args.incident, query),
            isolated=True,
        )
        print(args.out / result.incident_id / "report.html")
        for gap in result.ingestion_gaps:
            print("Evidence gap:", gap)
    elif command == "fetch":
        from connectors.transport import fetch_snapshot, stage

        from .graph import run

        with TemporaryDirectory() as tmp:
            entries = fetch_snapshot(args.case)
            folder = Path(tmp) / args.case
            stage(folder, entries)
            print(run(folder, create_only=True).incident_id)
    elif command == "selftest":
        selftest()
    elif command == "export-schemas":
        export_schemas()
    elif command == "validate-playbooks":
        count = validate_playbooks(ROOT / "playbooks")
        if not count:
            parser.error("no playbooks installed yet")
        print(f"{count} valid playbooks")
    elif command == "serve":
        import uvicorn

        from integrations import slack_config

        try:
            slack_config.load((slack_config.AUTO,))
            if os.getenv(slack_config.AUTO) == "1":
                slack_config.load((slack_config.WEBHOOK,))
                slack_config.check(os.environ)
                print("Slack completion notices enabled (no links or buttons).")
        except (OSError, ValueError):
            os.environ[slack_config.AUTO] = "0"
            print("Slack notices disabled. Check .env.slack with slack --check.")
        container = bool(os.getenv("INCIDENT_ROOT"))
        uvicorn.run(
            "ui.app:app",
            host="0.0.0.0" if container else "127.0.0.1",
            port=8080,
            reload=not container,
            reload_dirs=[
                str(ROOT / name)
                for name in ("core", "ui", "connectors", "integrations", "playbooks")
                if (ROOT / name).is_dir()
            ]
            if not container
            else None,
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
        summary = []
        for path in paths:
            connector = None
            if command == "run" and args.connections:
                from connectors.connections import ConnectedBundle

                connector = ConnectedBundle(path, args.connections)
            p = (
                replay(path)
                if command == "replay"
                else run(
                    path,
                    args.out,
                    isolated=args.isolated or connector is not None,
                    connector=connector,
                )
            )
            summary.append(
                {
                    "incident": p.incident_id,
                    "class": p.detection.failure_class,
                    "assessment": p.detection.assessment,
                    "severity": p.detection.severity,
                    "confidence": p.summary.confidence.value,
                    "cause": p.summary.why,
                }
            )
            print(
                f"{p.incident_id:24} {p.detection.failure_class:16} {p.detection.severity:9} {p.summary.confidence.value:<11.2f} {p.usage.tool_calls:<7} {p.usage.duration_sec:.2f}s"
            )
        if command == "run-all":
            from .memory import atomic

            args.out.mkdir(exist_ok=True, parents=True)
            atomic(args.out / "batch-summary.json", json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
