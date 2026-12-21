"""Five-stage LangGraph workflow. Only package artifacts are writable."""

import json
from hashlib import sha256
from pathlib import Path
from time import monotonic

import jsonschema
import yaml
from filelock import FileLock
from langgraph.graph import END, START, StateGraph

from connectors.file_bundle import FileBundle

from . import llm
from .budget import Budget
from .confidence import score
from .correlate import Correlation, claim, event
from .gateway import Gateway
from .hypotheses import investigate
from .memory import atomic, remember, signature
from .models import (
    Citation,
    Claim,
    Investigation,
    Package,
    Remediation,
    RootCause,
    Security,
    Summary,
    Template,
    Usage,
)
from .playbooks import candidates, load
from .security import mask, quarantine
from .state import State
from .verifier import verify_claim

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("OBSERVE_DETECT", "INVESTIGATE", "DIAGNOSE", "RECOMMEND", "PACKAGE")


class Session:
    """All mutable runtime resources belong to a single invocation."""

    def __init__(self, source, out, cfg):
        self.budget = Budget(cfg)
        self.cfg = cfg
        self.client = llm.client_for(cfg)
        self.books = load(ROOT / "playbooks")
        self.steps = []
        self.name = source.name
        self.g = Gateway(FileBundle(source, memory=out), out, self.name)
        self.folder = self.g.audit.parent
        self.ledger = self.g.ledger
        self.retry = False
        self.failures = set()

    def log(self, step, **fields):
        """Record a sanitized event with cumulative usage."""
        self.steps.append(
            dict(
                step=step,
                at_sec=self.budget.elapsed,
                tokens_in=self.budget.inputs,
                tokens_out=self.budget.outputs,
                **fields,
            )
        )

    def read(self, tool, **args):
        """Gate every read and discard quarantined items before reasoning."""
        if not self.budget.allow() and self.g.calls:
            return ()
        start = monotonic()
        self.budget.calls += 1
        rows = self.g.call(tool, **args)
        self.log(
            "read",
            tool=tool,
            args={k: mask(str(v))[0] for k, v in args.items()},
            evidence=[r.id for r in rows],
            duration_sec=round(monotonic() - start, 5),
        )
        flags = {f.evidence for f in self.ledger.flags}
        return tuple(r for r in rows if r.id not in flags)

    def ask(self, role, context, items):
        """Request constrained interpretation without granting access to dispatch."""
        result = llm.advise(self.client, role, context, items, self.budget)
        self.log(
            "model",
            role=role,
            choice=result.choice
            if result.choice
            in [*context.get("choices", []), "survive", "refute", "unavailable"]
            else "",
            version=self.cfg.prompt_version,
        )
        if result.choice == "unavailable":
            self.failures.add("Model review unavailable")
        return result
