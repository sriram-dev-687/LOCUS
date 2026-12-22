"""Local UTF-8 bundle adapter with bounded, relative source paths."""

import json
from pathlib import Path, PureWindowsPath
from typing import get_args

import yaml
from pydantic import AwareDatetime, TypeAdapter

from core.logparse import (
    DEFAULT_MAX_LOG_BYTES,
    DEFAULT_MAX_LOG_LINES,
    normalize_structured_log,
    parse_log_file,
)
from core.models import Bundle, Tool

from .base import Connector, Record


def relative(value: str) -> Path:
    """Reject absolute paths, streams, devices and parent traversal on all hosts."""
    win = PureWindowsPath(value)
    if (
        not win.parts
        or win.anchor
        or ":" in value
        or any(
            p.endswith((" ", ".")) or PureWindowsPath(p).is_reserved()
            for p in win.parts
        )
    ):
        raise PermissionError("unsafe bundle path")
    return Path(*win.parts)


DEFAULT_MAPPING = Path(__file__).with_name("mapping.yaml")


class FileBundle(Connector):
    def __init__(
        self,
        root: Path,
        mapping: Path = DEFAULT_MAPPING,
        memory: Path | None = None,
        max_log_lines: int = DEFAULT_MAX_LOG_LINES,
        max_log_bytes: int = DEFAULT_MAX_LOG_BYTES,
    ):
        self.memory = memory
        self.max_log_lines = max_log_lines
        self.max_log_bytes = max_log_bytes
        self.truncations: list[dict] = []
        self._truncation_keys: set[str] = set()
        self.root = root.resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("expected bundle directory")
        self.paths = yaml.safe_load(mapping.read_text(encoding="utf8"))
        if set(self.paths) != set(get_args(Tool)) - {
            "search_logs",
            "get_metric_window",
            "list_repo_files",
            "read_repo_range",
            "repo_blame",
        }:
            raise ValueError("mapping must specify every read tool")
        for value in self.paths.values():
            relative(value)

    def _safe(self, path: Path) -> Path:
        resolved = path.resolve()
        if not resolved.is_relative_to(self.root) or resolved != path:
            raise PermissionError("linked or external source")
        return resolved

    def _files(self, path: Path):
        self._safe(path)
        if path.is_dir():
            for child in sorted(path.iterdir()):
                yield from self._files(child)
        elif path.is_file():
            if path.stat().st_nlink != 1:
                raise PermissionError("linked source")
            yield path

    def _record_truncation(self, info: dict) -> None:
        key = f"{info['locator']}:{info['reason']}"
        if key not in self._truncation_keys:
            self._truncation_keys.add(key)
            self.truncations.append(info)

    def _emit_row(
        self,
        locator: str,
        row,
        *,
        window=None,
        needle=None,
        signature=None,
    ) -> Record | None:
        fields = row if isinstance(row, dict) else {}
        if window:
            stamp = fields.get("timestamp", fields.get("time"))
            if not stamp:
                return None
            try:
                parsed = TypeAdapter(AwareDatetime).validate_python(stamp)
            except ValueError:
                return None
            if not window[0] <= parsed <= window[1]:
                return None
        if signature and fields.get("signature") != signature:
            return None
        body = (
            row
            if isinstance(row, str)
            else json.dumps(row, ensure_ascii=False, sort_keys=True)
        )
        if body.strip() and (not needle or needle in body):
            return Record(locator=locator, raw=body)
        return None

    def _read_log_file(self, file: Path, loc: str, *, window=None, needle=None):
        ext = file.suffix.lower()
        emitted: list[Record] = []
        if ext in {".log", ".txt", ".md"}:
            records, truncated = parse_log_file(
                file,
                loc,
                max_lines=self.max_log_lines,
                max_bytes=self.max_log_bytes,
            )
            if truncated:
                self._record_truncation(truncated)
            for item_loc, row in records:
                rec = self._emit_row(item_loc, row, window=window, needle=needle)
                if rec is not None:
                    emitted.append(rec)
            return emitted
        if ext == ".jsonl":
            lines_read = 0
            bytes_read = 0
            with file.open(
                "r", encoding="utf-8-sig", errors="replace", newline=None
            ) as handle:
                index = 0
                for raw_line in handle:
                    enc_len = len(raw_line.encode("utf-8", errors="replace"))
                    if (
                        lines_read >= self.max_log_lines
                        or bytes_read + enc_len > self.max_log_bytes
                    ):
                        reason = (
                            "max_log_lines"
                            if lines_read >= self.max_log_lines
                            else "max_log_bytes"
                        )
                        self._record_truncation(
                            {
                                "locator": loc,
                                "reason": reason,
                                "lines_read": lines_read,
                                "bytes_read": bytes_read,
                                "limit": self.max_log_lines
                                if reason == "max_log_lines"
                                else self.max_log_bytes,
                            }
                        )
                        break
                    lines_read += 1
                    bytes_read += enc_len
                    if not raw_line.strip():
                        continue
                    try:
                        obj = json.loads(raw_line)
                    except ValueError:
                        raise ValueError("invalid bundle record") from None
                    item_loc = f"{loc}#{index}"
                    if isinstance(obj, dict):
                        obj = normalize_structured_log(obj, item_loc)
                    rec = self._emit_row(item_loc, obj, window=window, needle=needle)
                    if rec is not None:
                        emitted.append(rec)
                    index += 1
            return emitted
        try:
            raw = file.read_text(encoding="utf-8-sig")
            if ext == ".json":
                obj = json.loads(raw)
                rows = obj if isinstance(obj, list) else [obj]
            else:
                rows = [raw]
        except ValueError:
            raise ValueError("invalid bundle record") from None
        if len(rows) > self.max_log_lines:
            self._record_truncation(
                {
                    "locator": loc,
                    "reason": "max_log_lines",
                    "lines_read": self.max_log_lines,
                    "bytes_read": len(raw.encode("utf-8", errors="replace")),
                    "limit": self.max_log_lines,
                }
            )
            rows = rows[: self.max_log_lines]
        for index, row in enumerate(rows):
            item_loc = f"{loc}#{index}"
            if isinstance(row, dict):
                row = normalize_structured_log(row, item_loc)
            rec = self._emit_row(item_loc, row, window=window, needle=needle)
            if rec is not None:
                emitted.append(rec)
        return emitted

    def _read(
        self, tool: Tool, suffix=(), window=None, needle=None, signature=None
    ) -> list[Record]:
        path = self.root / relative(self.paths[tool])
        for part in suffix:
            path /= relative(part)
        self._safe(path)
        if tool == "list_alerts" and not path.is_file():
            raise ValueError("missing alert source")
        if suffix and path.is_dir():
            raise PermissionError("single file required")
        result = []
        for file in self._files(path):
            loc = file.relative_to(self.root).as_posix()
            if tool == "read_logs" and not suffix:
                result.extend(
                    self._read_log_file(file, loc, window=window, needle=needle)
                )
                continue
            try:
                raw = file.read_text(encoding="utf-8-sig")
                if suffix:
                    rows = [raw]
                elif file.suffix.lower() == ".json" or tool == "list_alerts":
                    obj = json.loads(raw)
                    rows = obj if isinstance(obj, list) else [obj]
                elif file.suffix.lower() == ".jsonl":
                    rows = [
                        json.loads(line) for line in raw.splitlines() if line.strip()
                    ]
                else:
                    rows = [raw]
                if tool == "list_alerts":
                    Bundle(alerts=rows)
            except ValueError:
                raise ValueError("invalid bundle record") from None
            for index, row in enumerate(rows):
                rec = self._emit_row(
                    f"{loc}#{index}",
                    row,
                    window=window,
                    needle=needle,
                    signature=signature,
                )
                if rec is not None:
                    result.append(rec)
        return result

    def list_alerts(
        self,
    ) -> list[Record]:
        """Read list alerts records within the mapped source."""
        return self._read("list_alerts")

    def read_logs(
        self,
        range: tuple[AwareDatetime, AwareDatetime] | None = None,
        filter: str | None = None,
    ) -> list[Record]:
        """Read read logs records within the mapped source."""
        return self._read("read_logs", window=range, needle=filter)

    def get_metrics(
        self,
    ) -> list[Record]:
        """Read get metrics records within the mapped source."""
        return self._read("get_metrics")

    def get_run_history(
        self,
    ) -> list[Record]:
        """Read get run history records within the mapped source."""
        return self._read("get_run_history")

    def get_config(self, path: str, version: str) -> list[Record]:
        """Read get config records within the mapped source."""
        return self._read("get_config", suffix=(version, path))

    def list_changes(
        self, window: tuple[AwareDatetime, AwareDatetime] | None = None
    ) -> list[Record]:
        """Read list changes records within the mapped source."""
        return self._read("list_changes", window=window)

    def read_repo_file(self, path: str, ref: str) -> list[Record]:
        """Read read repo file records within the mapped source."""
        return self._read("read_repo_file", suffix=(ref, path))

    def list_repo_commits(
        self,
    ) -> list[Record]:
        """Read list repo commits records within the mapped source."""
        return self._read("list_repo_commits")

    def search_past_incidents(
        self, signature: dict[str, str] | None = None
    ) -> list[Record]:
        """Read search past incidents records within the mapped source."""
        rows = self._read("search_past_incidents", signature=signature)
        if self.memory and signature:
            for file in sorted(self.memory.glob("*/signature.json")):
                if (
                    file.resolve() != file
                    or file.parent.name == self.root.name
                    or file.stat().st_nlink != 1
                ):
                    continue
                raw = file.read_text(encoding="utf8")
                if json.loads(raw).get("signature") == signature:
                    rows.append(Record(locator="memory/" + file.parent.name, raw=raw))
        return rows
