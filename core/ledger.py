"""Immutable evidence records with stable content identifiers."""

import json
from datetime import UTC, datetime
from hashlib import sha256

from .models import Evidence, Flag, Tool
from .security import mask, quarantine


class Ledger:
    def __init__(self) -> None:
        self.items: dict[str, Evidence] = {}
        self.flags: list[Flag] = []
        self.masked = 0

    def add(self, source: Tool, locator: str, raw: str) -> Evidence:
        """Mask before storage, deduplicate and flag possible instructions."""
        fact = quarantine(raw)
        path, n = mask(locator)
        digest = sha256(fact.excerpt.encode()).hexdigest()
        key = (
            "E-" + sha256(json.dumps([source, path, digest]).encode()).hexdigest()[:20]
        )
        if key not in self.items:
            self.items[key] = Evidence(
                id=key,
                source=source,
                locator=path,
                excerpt=fact.excerpt,
                retrieved_at=datetime.now(UTC),
                hash=digest,
            )
            self.masked += n + fact.masked
            if fact.flagged:
                self.flags.append(
                    Flag(evidence=key, note="Possible instruction in untrusted data")
                )
        return self.items[key]
