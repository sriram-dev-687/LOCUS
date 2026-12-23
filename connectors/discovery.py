"""Bounded source discovery and schema normalization for incident exports."""

import csv
import io
import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import yaml

from core.logparse import normalize_structured_log
from core.security import mask, quarantine

from .file_bundle import FileBundle

TEXT = {".log", ".txt", ".md"}
FORMATS = TEXT | {".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".yaml", ".yml"}
ALIASES = yaml.safe_load(
    Path(__file__).with_name("aliases.yaml").read_text(encoding="utf8")
)
SOURCES = {
    "list_alerts": "alert alerts incident incidents trigger signals notification notifications ticket tickets alarm",
    "get_run_history": "runs run_history executions jobs pipeline_runs history",
    "list_changes": "changes change_history deployments releases audit",
    "get_metrics": "metrics metric measurements samples",
    "list_repo_commits": "commits revisions",
    "read_logs": "logs log events entries traces errors dependencies lineage edges",
}
ROLES = {key: name for name, keys in SOURCES.items() for key in keys.split()}
WRAPPERS = {
    "payload",
    "data",
    "records",
    "items",
    "results",
    "export",
    "evidence",
    "bundle",
}
FAILURES = {"failed", "error", "critical", "failure", "breached", "firing", "unhealthy"}


def key(name):
    return re.sub(
        r"[\s.-]+", "_", re.sub(r"(?<=[a-z])(?=[A-Z])", "_", str(name))
    ).lower()


def role_for(name):
    stem = key(name)
    return ROLES.get(stem) or next(
        (ROLES[s] for s in reversed(stem.split("_")) if s in ROLES), None
    )


def normalize(obj, role):
    def depth_guard(node, level):
        if level > 20:
            raise ValueError("Record depth exceeds limit")
        if isinstance(node, (dict, list)):
            for item in node.values() if isinstance(node, dict) else node:
                depth_guard(item, level + 1)

    depth_guard(obj, 0)
    row = {key(k): v for k, v in obj.items()}
    if len(row) != len(obj):
        raise ValueError("Conflicting field names")
    for name, aliases in ALIASES.items():
        for alias in aliases.split():
            if row.get(name) is None and alias in row:
                row[name] = row[alias]
    if role == "list_alerts" and "kind" in row:
        row.setdefault("category", row["kind"])
    if (
        role == "read_logs"
        and row.get("event_type") == "COMPLETE"
        and isinstance(row.get("job"), dict)
        and isinstance(row.get("run"), dict)
        and isinstance(row.get("outputs"), list)
        and len(row["outputs"]) == 1
        and isinstance(row["outputs"][0], dict)
        and isinstance(row["outputs"][0].get("name"), str)
        and isinstance(row.get("inputs"), list)
        and row.get("event_time")
        and not isinstance(obj.get("component"), str)
    ):
        row.update(
            component=row["outputs"][0]["name"],
            upstream=[
                i["name"]
                for i in row["inputs"]
                if isinstance(i, dict) and isinstance(i.get("name"), str)
            ],
            timestamp=row["event_time"],
            origin="openlineage",
        )
    if role == "get_metrics" and row.get("sla_breached") is True:
        row.setdefault("anomaly", True)
        row.setdefault("status", "breached")
    if (
        role == "read_logs"
        and type(row.get("http_status")) is int
        and 400 <= row["http_status"] < 600
    ):
        row.setdefault("status_code", row["http_status"])
        row.setdefault("status", "error")
    if (
        "source" in row
        and "target" in row
        and role == "read_logs"
        and not row.get("component")
    ):
        row.update(component=row["target"], upstream=[row["source"]])
    if isinstance(row.get("upstream"), str):
        row["upstream"] = [s.strip() for s in row["upstream"].split(",") if s.strip()]
    if isinstance(row.get("status"), str):
        status = row["status"].lower().strip()
        row["status"] = {
            "succeeded": "success",
            "successful": "success",
            "active": "firing",
            "open": "firing",
            "closed": "resolved",
            "fatal": "critical",
            "err": "error",
        }.get(status, status)
    stamp = row.get("timestamp")
    if str(stamp).isdigit() and len(str(stamp)) in (10, 13):
        row["timestamp"] = datetime.fromtimestamp(
            int(stamp) / (1000 if len(str(stamp)) == 13 else 1), UTC
        ).isoformat()
    if isinstance(row.get("delay_minutes"), str) and re.fullmatch(
        r"\d+(\.\d+)?", row["delay_minutes"]
    ):
        row["delay_minutes"] = float(row["delay_minutes"])
    if isinstance(row.get("message"), str):
        text = row["message"]
        status = re.search(
            r"(?i)\b(?:HTTP(?:/\d(?:\.\d)?)?|status(?:_code)?)[ =:]+([45]\d\d)\b", text
        )
        if status:
            row.setdefault("status_code", int(status[1]))
            if not row.get("status"):
                row["status"] = "error"
        if not row.get("status") and re.search(
            r"(?i)\b(?:exception|failed|error|timeout|fatal|denied)\b", text
        ):
            row["status"] = "error"
    if not role:
        if row.get("kind") and row.get("target"):
            role = "list_changes"
        elif "run_id" in row and (
            "schema" in row or "status" in row and not row.get("message")
        ):
            role = "get_run_history"
        elif "level" in row or "severity" in row and "message" in row:
            role = "read_logs"
        else:
            role = "list_alerts"
    return role, row


def unpack(value, role, loc, depth=0):
    if depth > 12:
        raise ValueError("Incident nesting exceeds limit")
    if isinstance(value, list):
        for i, child in enumerate(value):
            yield from unpack(child, role, loc + f"/{i}", depth + 1)
        return
    if not isinstance(value, dict) or not value:
        raise ValueError("Expected nonempty incident records")
    # Extract Cloud Logging fields before key normalization loses the API's
    # camelCase names. Payloads are single log records, never bundle wrappers.
    if any(
        k in value
        for k in ("jsonPayload", "textPayload", "protoPayload", "httpRequest")
    ):
        yield loc, *normalize(normalize_structured_log(value, loc), "read_logs")
        return
    children = [
        (key(k), v)
        for k, v in value.items()
        if isinstance(v, (dict, list)) and key(k) in ROLES.keys() | WRAPPERS
    ]
    keys = {key(k) for k in value}
    if children and (
        not keys.intersection(
            {
                "component",
                "service",
                "status",
                "state",
                "level",
                "message",
                "timestamp",
                "run_id",
            }
        )
        or any(k in ROLES and k not in {"dependencies", "metric"} for k, _ in children)
    ):
        for k, v in children:
            yield from unpack(v, ROLES.get(k, role), loc + "/" + k, depth + 1)
        if not keys.intersection(
            {"component", "service", "status", "state", "level", "message", "run_id"}
        ):
            return
        value = {k: v for k, v in value.items() if key(k) not in dict(children)}
    yield loc, *normalize(value, role)


def parse_records(text, ext, role, loc):
    if ext in {".csv", ".tsv"}:
        reader = csv.DictReader(
            io.StringIO(text), delimiter="\t" if ext == ".tsv" else ",", strict=True
        )
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(
            reader.fieldnames
        ):
            raise ValueError("Invalid column names")
        for i, row in enumerate(reader):
            if None in row or None in row.values():
                raise ValueError("Inconsistent columns")
            for k, v in row.items():
                if v.startswith(("{", "[")):
                    row[k] = json.loads(v)
                elif v in ("true", "false"):
                    row[k] = v == "true"
            yield from unpack(row, role, f"{loc}#{i}")
        return
    if ext in {".jsonl", ".ndjson"}:
        for i, line in enumerate(text.splitlines()):
            if line.strip():
                yield from unpack(json.loads(line), role, f"{loc}#{i}")
        return
    if ext in {".yaml", ".yml"}:
        if any(
            isinstance(t, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken))
            for t in yaml.scan(text)
        ):
            raise ValueError("YAML references are not supported")
        value = yaml.safe_load(text)
        value = json.loads(json.dumps(value, default=str))
    else:
        value = json.loads(text)
    for i, row in enumerate(value if isinstance(value, list) else [value]):
        yield from unpack(row, role, f"{loc}#{i}")


class DiscoveryBundle(FileBundle):
    """Index inputs once. Subsequent tool calls filter the same source snapshot."""

    def __init__(self, source: Path, **kwargs):
        self.single = source if source.is_file() else None
        super().__init__(source.parent if self.single else source, **kwargs)
        self.index = None
        self.gaps = []
        self.inventory = []
        self.assets = {}
        self.lineage_events = []
        self.flags = {}

    def _scan(self):
        index = defaultdict(list)
        total = 0
        count = 0
        paths = [self.single] if self.single else self._files(self.root)
        for n, path in enumerate(paths, 1):
            self._safe(path)
            if n > 512 or path.stat().st_nlink != 1:
                raise ValueError("Input file limit or linked file")
            rel = path.relative_to(self.root)
            loc = rel.as_posix()
            ext = path.suffix.lower()
            total += path.stat().st_size
            if total > 32 * 1024 * 1024:
                raise ValueError("Incident exceeds 32 MiB")
            entry = {
                "path": mask(loc)[0],
                "type": ext.lstrip("."),
                "records": 0,
                "status": "indexed",
                "bytes": path.stat().st_size,
            }
            self.inventory.append(entry)
            if quarantine(loc).flagged:
                entry.update(
                    status="skipped", reason="untrusted filename", path="[quarantined]"
                )
                self.gaps.append("Untrusted filename skipped")
                continue
            if rel.parts[0] in {"config", "contracts", "past_incidents", "lineage"} or (
                rel.parts[0] == "repo" and path.name != "commits.json"
            ):
                if ext in FORMATS | {".sql", ".py", ".java", ".patch", ".diff"}:
                    self.assets[loc] = path
                    entry.update(status="snapshot", records=1)
                else:
                    entry.update(status="skipped", reason="unsupported snapshot")
                continue
            if ext not in FORMATS:
                entry.update(status="skipped", reason="unsupported format")
                self.gaps.append("Unsupported evidence format")
                continue
            role = role_for(path.stem) or next(
                (ROLES[key(p)] for p in reversed(rel.parts[:-1]) if key(p) in ROLES),
                None,
            )
            role = next(
                (
                    method
                    for method, name in self.paths.items()
                    if method in SOURCES and name == loc
                ),
                role,
            )
            try:
                if ext in TEXT:
                    entries = (
                        (
                            r.locator,
                            "read_logs",
                            normalize(json.loads(r.raw), "read_logs")[1],
                        )
                        for r in self._read_log_file(path, loc)
                    )
                else:
                    entries = parse_records(
                        path.read_text(encoding="utf-8-sig"), ext, role, loc
                    )
                for i, (locator, tool, row) in enumerate(entries):
                    if i >= self.max_log_lines and tool == "read_logs":
                        self._record_truncation(
                            {
                                "locator": loc,
                                "reason": "max_log_lines",
                                "lines_read": i,
                                "bytes_read": path.stat().st_size,
                                "limit": self.max_log_lines,
                            }
                        )
                        break
                    entry["records"] += 1
                    count += 1
                    if count > 60000:
                        raise ValueError("Too many observations")
                    if tool == "read_logs":
                        row = normalize_structured_log(row, locator)
                    index[tool].append((locator, row))
            except (
                yaml.YAMLError,
                csv.Error,
                RecursionError,
                TypeError,
                OverflowError,
                ValueError,
            ):
                raise ValueError("Invalid incident export") from None
        # A bare logger prefix may name a component, but only trust an exact
        # match against a known structured identifier. Never guess from prose.
        known = {
            row["component"]
            for tool in ("list_alerts", "get_run_history", "list_repo_commits")
            for _, row in index[tool]
            if isinstance(row.get("component"), str)
            and re.fullmatch(r"[a-zA-Z][\w.-]{1,95}", row["component"])
            and not quarantine(json.dumps(row)).flagged
        }
        previous = None
        for loc, row in index["read_logs"]:
            if (
                not row.get("component")
                and row.get("timestamp")
                and row.get("level") in {"error", "critical"}
            ):
                prefix = str(row.get("message", "")).partition(" ")[0]
                if prefix in known:
                    row["component"] = prefix
            if (
                not row.get("component")
                and not row.get("timestamp")
                and not row.get("raw_timestamp")
                and row.get("frames")
                and previous
            ):
                prior_loc, prior = previous
                match = re.fullmatch(r"(.+)#L(\d+)", prior_loc)
                if (
                    match
                    and loc.split("-L")[0] == f"{match[1]}#L{int(match[2]) + 1}"
                    and prior.get("component") in known
                    and prior.get("timestamp")
                    and prior.get("level") in {"error", "critical"}
                    and not quarantine(json.dumps(prior)).flagged
                ):
                    row.update(
                        component=prior["component"], timestamp=prior["timestamp"]
                    )
            previous = (loc, row)
        from integrations.base import invoke
        from integrations.openlineage import parse

        def load_lineage():
            records = []
            for name, path in self.assets.items():
                if name.startswith("lineage/") and name.endswith(".jsonl"):
                    for i, line in enumerate(
                        self._safe(path).read_text(encoding="utf-8-sig").splitlines(), 1
                    ):
                        clean = quarantine(line)
                        if not clean.flagged and line.strip():
                            records.append((name + f"#L{i}", clean.excerpt))
            return parse(records)

        self.ol, self.ol_meta = invoke(
            "openlineage", None, self.flags.get("openlineage", True), load_lineage
        )
        index["get_run_history"].extend(self.ol.data.get("runs", []))
        index["read_logs"].extend(self.ol.data.get("links", []))
        if not index["list_alerts"]:
            # Derived triggers retain the source locator. They are never independent corroboration.
            best = {}
            for tool in ("get_metrics", "get_run_history", "read_logs"):
                for loc, row in index[tool]:
                    if quarantine(json.dumps(row)).flagged:
                        continue
                    comp = str(row.get("component") or "unknown")
                    rank = (
                        str(row.get("status") or row.get("level")).lower() in FAILURES
                        or row.get("anomaly") is True,
                        str(row.get("timestamp") or ""),
                    )
                    if comp not in best or rank > best[comp][0]:
                        best[comp] = (rank, loc, row)
            for _, loc, row in best.values():
                index["list_alerts"].append((loc, {**row, "derived_trigger": True}))
        if not index["list_alerts"]:
            raise ValueError("No readable signals or observations")
        return index

    def _read(self, tool, suffix=(), window=None, needle=None, signature=None):
        if tool not in SOURCES:
            if self.single:
                return []
            return super()._read(tool, suffix, window, needle, signature)
        if self.index is None:
            self.index = self._scan()
        return [
            r
            for loc, row in self.index[tool]
            if (
                r := self._emit_row(
                    loc, row, window=window, needle=needle, signature=signature
                )
            )
        ]
