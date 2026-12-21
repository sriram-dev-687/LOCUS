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

    def observe(self, s: State):
        """Ingest related observations and select a class."""
        self.log(STAGES[0])
        records = [
            e
            for tool in (
                "list_alerts",
                "get_metrics",
                "get_run_history",
                "list_changes",
                "read_logs",
                "list_repo_commits",
            )
            for e in self.read(tool)
        ]
        alerts = [e for e in self.ledger.items.values() if e.source == "list_alerts"]
        events = [event(e) for e in records]
        if not any(e.source == "list_alerts" for e in events):
            events.append(
                event(alerts[0]).model_copy(
                    update={
                        "data": {},
                        "component": "unknown",
                        "status": "",
                        "when": None,
                    }
                )
            )
            self.failures.add("Clean alert required")
        org = yaml.safe_load((ROOT / "org_context.yaml").read_text(encoding="utf8"))
        org_entry = self.ledger.add("get_config", "org_context.yaml", json.dumps(org))
        org = json.loads(org_entry.excerpt)
        self.c = Correlation(events, org, org_entry)
        choices = candidates(self.books, self.c.local + self.c.alerts)
        pick = self.ask(
            "classify", {"choices": choices}, [e.item for e in self.c.alerts]
        ).choice
        self.book = self.books[pick if pick in choices else choices[0]]
        self.log("playbook", name=self.book.failure_class, version=self.book.version)
        self.key = signature(self.c, self.book)
        return {
            "detection": self.c.detect(self.book),
            "evidence": tuple(self.ledger.items.values()),
        }

    def probe(self, s: State):
        """Run paired checks, then gather independent corroboration on retries."""
        c = self.c
        self.log(
            STAGES[1],
            diff=c.diff,
            templates={k: sorted(v) for k, v in c.templates.items()},
            iteration=len(s.loops),
        )
        if not s.loops:
            self.past = [
                e.id
                for e in self.read("search_past_incidents", signature=self.key)
                if event(e).data.get("incident_id") != self.name
            ]
            templates = {
                t.id: {"statement": t.statement, "predictions": t.predictions}
                for t in self.book.hypothesis_templates
            }
            proposals = self.ask(
                "hypotheses", {"templates": templates}, [c.first.item]
            ).hypotheses
            updated = []
            for h in self.book.hypothesis_templates:
                fields = proposals.get(h.id, {})
                try:
                    t = Template(
                        id=h.id,
                        checks=h.checks,
                        statement=fields["statement"],
                        predictions=fields["predictions"],
                    )
                    fact = quarantine(json.dumps(fields))
                    if (
                        len(t.predictions) != len(h.checks)
                        or fact.flagged
                        or fact.masked
                    ):
                        t = h
                except (KeyError, ValueError):
                    t = h
                updated.append(t)
            self.book = self.book.model_copy(update={"hypothesis_templates": updated})
            self.log("opened", ids=list(templates))
        else:
            # Broaden a sparse change window to independently dated repository commits.
            commits = self.read("list_repo_commits")
            self.read("get_metrics")
            self.extra = commits
        hypotheses = investigate(self.book, c, self.read, getattr(self, "extra", ()))
        self.log("checked", hypotheses=[h.model_dump() for h in hypotheses])
        self.log("closed", ids=[h.id for h in hypotheses if h.status == "rejected"])
        return {
            "hypotheses": tuple(hypotheses),
            "evidence": tuple(self.ledger.items.values()),
        }
