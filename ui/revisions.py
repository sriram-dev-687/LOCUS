"""Revision-bound review records and publication of completed investigations."""

import unicodedata
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from typing import Literal

from fastapi import HTTPException
from filelock import FileLock, Timeout
from pydantic import AwareDatetime, Field, field_validator

from core.memory import atomic
from core.models import Model, Package
from core.security import mask


class DecisionInput(Model):
    choice: Literal["approve", "reject", "request_more_investigation"]
    revision: str = Field(max_length=64)
    reviewer: str | None = Field(default=None, max_length=120)
    comment: str | None = Field(default=None, max_length=2000)


def clean(text: str | None) -> str:
    """Treat reviewer text as untrusted metadata, never as investigation input."""
    text = "".join(
        c
        for c in (text or "")
        if c.isspace() or not unicodedata.category(c).startswith("C")
    )
    try:
        return mask(" ".join(text.split()))[0]
    except RecursionError:
        return "[MASKED]"


class Record(Model):
    choice: Literal["approve", "reject", "request_more_investigation"]
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    at: AwareDatetime
    # Older single-write records contained only choice, revision and time.
    incident_id: str = ""
    reviewer: str = ""
    comment: str = ""
    summary: str = ""
    scope: (
        Literal["evidence_request", "monitoring", "proposal", "investigation"] | None
    ) = None

    @field_validator("reviewer", "comment", "summary")
    @classmethod
    def sanitize(cls, text: str) -> str:
        return clean(text)

    def row(self, name: str) -> dict:
        return {
            **self.model_dump(mode="json", exclude={"scope"}),
            "incident_id": self.incident_id or name,
        }


class Review(Model):
    """Metadata outside the immutable graph package, including upload provenance."""

    revision: str
    source: Literal["mounted", "upload"]
    history: list[Record] = Field(default_factory=list)
    parent_id: str | None = None
    parent_revision: str | None = None

    def save(self, path: Path):
        atomic(path / "review.json", self.model_dump_json(indent=2))


def revision(p: Package) -> str:
    return sha256(p.model_dump_json().encode()).hexdigest()


def read_review(path: Path, p: Package) -> tuple[Review, Record | None]:
    """Never represent a corrupt or stale sidecar as approval of today's package."""
    current = revision(p)
    review = Review(revision=current, source="mounted")
    decision = None
    try:
        for file in (path / "review.json", path / "decision.json"):
            if file.is_symlink():
                raise ValueError
            if not file.exists():
                continue
            if not file.is_file() or file.stat().st_nlink != 1:
                raise ValueError
            if file.name == "review.json":
                review = Review.model_validate_json(file.read_bytes())
                if review.revision != current:
                    raise ValueError
            else:
                decision = Record.model_validate_json(file.read_bytes())
                if decision.revision != current or decision.incident_id not in (
                    "",
                    p.incident_id,
                ):
                    raise ValueError
    except (ValueError, OSError):
        raise HTTPException(
            409, "Inconsistent review record. Check this revision."
        ) from None
    return review, decision


@contextmanager
def locked(root: Path, name: str):
    """Share core.graph.run's lock; don't queue an action against a changing report."""
    file = root / ("." + sha256(name.encode()).hexdigest() + ".lock")
    try:
        with FileLock(str(file), timeout=0):
            yield
    except Timeout:
        raise HTTPException(
            409, "Investigation in progress. Retry after it finishes."
        ) from None


@contextmanager
def staging(root: Path, name: str):
    """Isolate partial graph writes and its nested lock; retain only memory hints."""
    root = root.resolve()
    root.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=root, prefix=".pending-") as temp:
        work = Path(temp)
        for file in root.glob("*/signature.json"):
            if (
                file.parent.name.casefold() != name.casefold()
                and file.resolve() == file
                and file.is_file()
                and file.stat().st_nlink == 1
            ):
                (work / file.parent.name).mkdir()
                copyfile(file, work / file.parent.name / file.name)
        yield work


def publish_revision(path: Path, staged: Path, previous: str):
    """Move the entire previous run aside before publishing, never replace an archive."""
    archive = path.parent / ".revisions" / path.name / previous
    if archive.resolve() != archive or archive.exists() or archive.is_symlink():
        raise ValueError("Unavailable revision archive")
    archive.parent.mkdir(parents=True, exist_ok=True)
    path.rename(archive)
    try:
        staged.rename(path)
    except OSError:
        archive.rename(path)
        raise
