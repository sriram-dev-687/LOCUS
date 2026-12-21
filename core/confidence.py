"""Conservative heuristic confidence pending field calibration."""

from .models import Confidence


def score(
    sources: int,
    predictions: int,
    survived: bool,
    contradictions: int,
    verified: float,
    thin: bool,
) -> Confidence:
    """Require confirmation across sources and a critic pass for high confidence."""
    value = (
        0.12
        + 0.15 * min(sources, 3)
        + 0.14 * min(predictions, 3)
        + 0.14 * survived
        - 0.2 * contradictions
    ) * verified
    value = round(
        max(0, min(0.35 if thin or not survived or contradictions else 0.96, value)), 2
    )
    return Confidence(
        value=value,
        band="HIGH" if value >= 0.8 else "MEDIUM" if value >= 0.5 else "LOW",
    )
