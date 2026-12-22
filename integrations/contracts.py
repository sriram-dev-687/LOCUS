"""ODCS consumer compatibility, with an independent snapshot fallback."""

import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from .base import AdapterResult


def diff(before, after, table="", source="builtin_diff"):
    changes = []
    for name in sorted(before.keys() | after.keys()):
        path = f"{table}.{name}" if table else name
        old, new = before.get(name), after.get(name)

        def describe(v):
            if not isinstance(v, dict):
                return str(v), None
            return (
                v.get("logicalType", v.get("type", "unknown")),
                v.get("nullable", not v.get("required", False)),
            )

        a, na = describe(old)
        b, nb = describe(new)
        if name not in after:
            change = "removed"
        elif name not in before:
            change = "added"
        elif a != b:
            change = f"{a} -> {b}"
        elif na != nb:
            change = f"nullable {na} -> {nb}"
        else:
            continue
        changes.append(
            {
                "path": path,
                "change": change,
                "severity": "compatible"
                if change == "added" and nb is not False
                else "breaking",
                "source": source,
            }
        )
    return changes


def decode(text):
    if re.search(
        r"(?i)(://|\$ref|authoritativeDefinitions|file:|!include|!env|\$\{)", text
    ):
        raise ValueError("External references prohibited")
    if any(
        isinstance(t, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken))
        for t in yaml.scan(text)
    ):
        raise ValueError("YAML aliases prohibited")
    data = yaml.safe_load(text)
    if data.get("kind") != "DataContract" or not data.get("schema"):
        raise ValueError("Expected ODCS")
    return {s["name"]: {p["name"]: p for p in s["properties"]} for s in data["schema"]}


def compare(before, after, timeout=90):
    try:
        a, b = decode(before), decode(after)
        binary = Path(sys.executable).with_name(
            "datacontract.exe" if os.name == "nt" else "datacontract"
        )
        if not binary.is_file():
            return AdapterResult("unavailable", warnings=["Data Contract CLI missing"])
        env = {
            k: os.environ[k]
            for k in (
                "PATH",
                "SystemRoot",
                "TEMP",
                "TMP",
                "WINDIR",
                "USERPROFILE",
                "LOCALAPPDATA",
                "APPDATA",
                "SYSTEMDRIVE",
                "HOMEDRIVE",
                "HOMEPATH",
                "COMSPEC",
            )
            if k in os.environ
        }
        env.update(NO_COLOR="1", PYTHONUTF8="1", DO_NOT_TRACK="1")
        with TemporaryDirectory() as directory:
            for name, text in [("before", before), ("after", after)]:
                (Path(directory) / (name + ".yaml")).write_text(text, encoding="utf8")
            results = []
            for cmd in ("breaking", "changelog"):
                p = subprocess.run(
                    [
                        str(binary),
                        cmd,
                        "before.yaml",
                        "after.yaml",
                        "--no-inline-references",
                    ],
                    shell=False,
                    check=False,
                    cwd=directory,
                    timeout=timeout,
                    env=env,
                    capture_output=True,
                    encoding="utf8",
                    errors="replace",
                )
                if (
                    p.returncode not in ((0, 1) if cmd == "breaking" else (0,))
                    or not p.stdout.strip()
                ):
                    return AdapterResult(
                        "failed", warnings=[cmd + " failed to validate ODCS"]
                    )
                results.append(p)
        report = results[0].stdout
        if "Perspective" not in report and "No changes" not in report:
            return AdapterResult(
                "failed", warnings=["Unexpected ODCS compatibility result"]
            )
        rows = []
        for line in report.splitlines():
            cells = [s.strip() for s in line.split("│")[1:-1]]
            if len(cells) == 7 and cells[0] in ("ERROR", "WARNING", "INFO"):
                severity = {"ERROR": "breaking", "WARNING": "warning", "INFO": "info"}[
                    cells[0]
                ]
                rows.append(
                    {
                        "severity": severity,
                        "path": cells[3],
                        "change": f"{cells[4]} -> {cells[5]}"
                        if cells[4] and cells[5]
                        else cells[1],
                        "source": "datacontract-cli",
                    }
                )
        changes = [
            item
            for t in sorted(a.keys() | b.keys())
            for item in diff(a.get(t, {}), b.get(t, {}), t, "datacontract-cli")
        ]
        for item in changes:
            match = next(
                (
                    r
                    for r in rows
                    if r["path"]
                    .replace(".properties.", ".")
                    .startswith("schema." + item["path"] + ".")
                    or r["path"].endswith("." + item["path"].split(".")[-1])
                ),
                None,
            )
            if match:
                item["severity"] = match["severity"]
        warnings = (
            ["CLI found additional contract changes"]
            if results[0].returncode
            and not any(c["severity"] == "breaking" for c in changes)
            else []
        )
        return AdapterResult(
            "partial" if warnings else "ok",
            {
                "changes": changes or rows,
                "schemas": {
                    t: {k: v.get("logicalType", "STRING") for k, v in fields.items()}
                    for t, fields in b.items()
                },
                "breaking": bool(results[0].returncode),
                "entries": rows,
                "changelog": results[1].stdout[:5000],
            },
            warnings=warnings,
        )
    except (
        ValueError,
        AttributeError,
        TypeError,
        KeyError,
        yaml.YAMLError,
        subprocess.TimeoutExpired,
        OSError,
    ) as exc:
        return AdapterResult(
            "failed", warnings=["Contract check failed: " + type(exc).__name__]
        )
