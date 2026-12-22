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
        self.masker = None
        self.seen = {}

    def add(self, source: Tool, locator: str, raw: str) -> Evidence:
        """Mask before storage, deduplicate and flag possible instructions."""
        cache_key = (source, locator, sha256(raw.encode()).digest())
        if cache_key in self.seen:
            return self.seen[cache_key]
        fact = quarantine(raw, metadata=False)
        if self.masker:
            clean, count = self.masker.clean(
                fact.excerpt,
                code=locator.split("#")[0]
                .lower()
                .endswith((".sql", ".py", ".java", ".diff", ".patch", ".yaml", ".yml")),
            )
            fact = fact.model_copy(
                update={"excerpt": clean, "masked": fact.masked + count}
            )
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
                quarantined=fact.flagged,
                retrieved_at=datetime.now(UTC),
                hash=digest,
            )
            self.masked += n + fact.masked
            if fact.flagged:
                self.flags.append(
                    Flag(evidence=key, note="Possible instruction in untrusted data")
                )
        self.seen[cache_key] = self.items[key]
        return self.items[key]
