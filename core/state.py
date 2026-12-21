"""Shared values carried between graph nodes."""

from .models import (
    Claim,
    Detection,
    Evidence,
    Hypothesis,
    Model,
    Package,
    Security,
    Usage,
)


class State(Model):
    incident_id: str
    evidence: tuple[Evidence, ...] = ()
    detection: Detection | None = None
    hypotheses: tuple[Hypothesis, ...] = ()
    claims: tuple[Claim, ...] = ()
    loops: tuple[str, ...] = ()
    security: Security = Security(
        masked_items=0, injection_flags=[], blocked_actions=[]
    )
    usage: Usage | None = None
    package: Package | None = None
