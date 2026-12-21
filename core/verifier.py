"""Mechanical grounding checks. Semantic entailment requires separate review."""

import re
from collections.abc import Mapping
from hashlib import sha256

from .models import Claim, Evidence


def verify_claim(claim: Claim, items: Mapping[str, Evidence]) -> None:
    """Fail closed on missing, altered or misquoted evidence."""
    for citation in claim.evidence:
        item = items.get(citation.id)
        if not item or item.id != citation.id or citation.quote not in item.excerpt:
            raise ValueError("missing evidence or unmatched quotation")
        if item.hash != sha256(item.excerpt.encode()).hexdigest():
            raise ValueError("evidence hash mismatch")
    for quote in re.findall(r'["“]([^"”]+)["”]', claim.text):
        if not any(quote in c.quote for c in claim.evidence):
            raise ValueError("unsubstantiated inline quotation")
