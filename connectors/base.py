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
