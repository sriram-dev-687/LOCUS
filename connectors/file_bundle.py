"""Local UTF-8 bundle adapter with bounded, relative source paths."""

import json
from pathlib import Path, PureWindowsPath
from typing import get_args

import yaml
from pydantic import AwareDatetime, TypeAdapter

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
        self, root: Path, mapping: Path = DEFAULT_MAPPING, memory: Path | None = None
    ):
        self.memory = memory
        self.root = root.resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("expected bundle directory")
        self.paths = yaml.safe_load(mapping.read_text(encoding="utf8"))
        if set(self.paths) != set(get_args(Tool)):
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
                fields = row if isinstance(row, dict) else {}
                if window:
                    stamp = fields.get("timestamp", fields.get("time"))
                    if (
                        not stamp
                        or not window[0]
                        <= TypeAdapter(AwareDatetime).validate_python(stamp)
                        <= window[1]
                    ):
                        continue
                if signature and fields.get("signature") != signature:
                    continue
                body = (
                    row
                    if isinstance(row, str)
                    else json.dumps(row, ensure_ascii=False, sort_keys=True)
                )
                if body.strip() and (not needle or needle in body):
                    result.append(Record(locator=f"{loc}#{index}", raw=body))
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
