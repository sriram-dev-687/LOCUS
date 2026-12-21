"""Single dispatch point for all investigation reads."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import get_args

from pydantic import ConfigDict, ValidationError, validate_call

from connectors.base import Connector

from .ledger import Ledger
from .models import Block, Evidence, Tool


class Gateway:
    def __init__(self, connector: Connector, out: Path, incident_id: str):
        if not re.fullmatch(
            r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,95}", incident_id
        ) or incident_id.endswith("."):
            raise ValueError("invalid incident ID")
        folder = out.resolve() / incident_id
        root = getattr(connector, "root", None)
        if folder.resolve() != folder or (root and folder.is_relative_to(root)):
            raise ValueError("unsafe audit directory")
        folder.mkdir(parents=True, exist_ok=True)
        self.audit = folder / "blocked_actions.json"
        if self.audit.is_symlink():
            raise ValueError("linked audit file")
        self.blocks = (
            [
                Block.model_validate(x)
                for x in json.loads(self.audit.read_text(encoding="utf8"))
            ]
            if self.audit.exists()
            else []
        )
        self._save()
        self.ledger = Ledger()
        self.calls = 0
        self._reads = {
            name: validate_call(
                getattr(connector, name), config=ConfigDict(hide_input_in_errors=True)
            )
            for name in get_args(Tool)
        }

    def _save(self) -> None:
        with NamedTemporaryFile(
            mode="w", dir=self.audit.parent, delete=False, encoding="utf8"
        ) as f:
            json.dump([b.model_dump(mode="json") for b in self.blocks], f, indent=2)
        Path(f.name).replace(self.audit)

    def _deny(self, tool: str, reason: str) -> None:
        verb = (
            re.split(r"[^a-z]", tool.lower(), maxsplit=1)[0]
            if isinstance(tool, str)
            else ""
        )
        safe = (
            tool
            if tool in get_args(Tool)
            else verb
            if verb
            in {
                "write",
                "restart",
                "redeploy",
                "delete",
                "grant",
                "revoke",
                "update",
                "set",
                "apply",
                "change",
            }
            else "unknown"
        )
        self.blocks.append(Block(tool=safe, reason=reason, at=datetime.now(UTC)))
        self._save()
        raise PermissionError(reason) from None

    def call(self, tool: str, **args) -> tuple[Evidence, ...]:
        """Dispatch only exact read methods. Never persist raw arguments."""
        self.calls += 1
        if type(tool) is not str or tool not in self._reads:
            self._deny(tool, "tool not allowed")
        try:
            records = self._reads[tool](**args)
        except (PermissionError, ValidationError):
            self._deny(tool, "unsafe path or invalid arguments")
        return tuple(self.ledger.add(tool, r.locator, r.raw) for r in records)
