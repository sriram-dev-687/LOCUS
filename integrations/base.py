"""Common result, version reporting and failure containment."""

from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from time import monotonic
from typing import Literal


@dataclass
class AdapterResult:
    status: Literal["ok", "partial", "unavailable", "failed"] = "ok"
    data: dict = field(default_factory=dict)
    evidence_ids: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def invoke(name, distribution, enabled, fn, *args):
    start = monotonic()
    try:
        installed = version(distribution) if distribution else "1"
        result = (
            fn(*args)
            if enabled
            else AdapterResult("unavailable", warnings=["Disabled by configuration"])
        )
    except (ImportError, PackageNotFoundError):
        installed = "unavailable"
        result = AdapterResult("unavailable", warnings=["Local dependency unavailable"])
    except Exception as exc:  # noqa: BLE001 - untrusted input must not stop other adapters
        installed = locals().get("installed", "unknown")
        result = AdapterResult(
            "failed", warnings=["Adapter failure (" + type(exc).__name__ + ")"]
        )
    meta = {
        "name": name,
        "version": installed,
        "status": result.status,
        "warnings": result.warnings,
        "evidence": result.evidence_ids,
        "seconds": round(monotonic() - start, 5),
    }
    return result, meta
