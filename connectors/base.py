"""Internal connector contract. Raw records must pass through Gateway."""

from abc import ABC, abstractmethod

from pydantic import AwareDatetime

from core.models import Model


class Record(Model):
    locator: str
    raw: str


class Connector(ABC):
    @abstractmethod
    def list_alerts(
        self,
    ) -> list[Record]:
        """Read list alerts records within the mapped source."""
        ...

    @abstractmethod
    def read_logs(
        self,
        range: tuple[AwareDatetime, AwareDatetime] | None = None,
        filter: str | None = None,
    ) -> list[Record]:
        """Read read logs records within the mapped source."""
        ...

    @abstractmethod
    def get_metrics(
        self,
    ) -> list[Record]:
        """Read get metrics records within the mapped source."""
        ...

    @abstractmethod
    def get_run_history(
        self,
    ) -> list[Record]:
        """Read get run history records within the mapped source."""
        ...

    @abstractmethod
    def get_config(self, path: str, version: str) -> list[Record]:
        """Read get config records within the mapped source."""
        ...

    @abstractmethod
    def list_changes(
        self, window: tuple[AwareDatetime, AwareDatetime] | None = None
    ) -> list[Record]:
        """Read list changes records within the mapped source."""
        ...

    @abstractmethod
    def read_repo_file(self, path: str, ref: str) -> list[Record]:
        """Read read repo file records within the mapped source."""
        ...

    @abstractmethod
    def list_repo_commits(
        self,
    ) -> list[Record]:
        """Read list repo commits records within the mapped source."""
        ...

    @abstractmethod
    def search_past_incidents(
        self, signature: dict[str, str] | None = None
    ) -> list[Record]:
        """Read search past incidents records within the mapped source."""
        ...

    def search_logs(self, needle: str) -> list[Record]:
        if not 1 <= len(needle) <= 96:
            raise PermissionError("invalid search")
        return self.read_logs(filter=needle)[:100]

    def get_metric_window(
        self, start: AwareDatetime, end: AwareDatetime
    ) -> list[Record]:
        import json
        from datetime import datetime

        if start > end or (end - start).total_seconds() > 86400:
            raise PermissionError("invalid metric window")
        rows = []
        for record in self.get_metrics():
            try:
                when = datetime.fromisoformat(json.loads(record.raw)["timestamp"])
                if start <= when <= end:
                    rows.append(record)
            except (ValueError, KeyError, TypeError):
                continue
        return rows[:500]

    def list_repo_files(self) -> list[Record]:
        rows = []
        for name, path in getattr(self, "assets", {}).items():
            if name.startswith(("past_incidents/", "lineage/")):
                continue
            if self._safe(path).stat().st_nlink != 1 or path.stat().st_size > 2_000_000:
                raise PermissionError("invalid snapshot")
            text = path.read_text(encoding="utf-8-sig")
            if text.strip():
                rows.append(Record(locator=name, raw=text))
        return rows

    def read_repo_range(self, path: str, start: int, end: int) -> list[Record]:
        if (
            not 1 <= start <= end <= start + 199
            or not path.startswith("repo/")
            or path not in getattr(self, "assets", {})
        ):
            raise PermissionError("invalid repository range")
        rows = [r for r in self.list_repo_files() if r.locator == path]
        if not rows:
            return []
        raw = "\n".join(rows[0].raw.splitlines()[start - 1 : end])
        return (
            [Record(locator=path + f"#L{start}-L{end}", raw=raw)] if raw.strip() else []
        )

    def repo_blame(self, path: str, line: int) -> list[Record]:
        import json

        if (
            line < 1
            or path not in getattr(self, "assets", {})
            or not path.startswith("repo/")
        ):
            raise PermissionError("invalid repository path")
        result = []
        for r in self.list_repo_commits():
            commit = json.loads(r.raw)
            target = commit.get("path", commit.get("target", ""))
            if (
                target
                and (path == target or path.endswith("/" + target))
                and commit.get("start_line", line + 1)
                <= line
                <= commit.get("end_line", 0)
            ):
                result.append(r)
        return result
