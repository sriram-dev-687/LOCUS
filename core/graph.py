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

    def diagnose(self, s: State):
        """Challenge the leader, check every citation and bound uncertainty."""
        self.log(STAGES[2])
        c = self.c
        h = s.hypotheses[0]
        items = [self.ledger.items[r.id] for r in h.evidence]
        confirmed = h.status == "confirmed"
        missing = sorted(self.failures)
        if not (c.good and c.bad):
            missing.append("Paired successful and failed runs")
        if confirmed and h.id != self.book.hypothesis_templates[0].id:
            missing.append(
                "Direct evidence linking the alternative cause to the symptom"
            )
        if not confirmed:
            missing.append("A fully confirmed hypothesis")
        for tool in self.book.required_evidence:
            if tool == "list_changes" and any(
                e.source == "list_repo_commits" for e in items
            ):
                continue
            if tool not in {
                e.source for e in s.evidence if e.locator != "org_context.yaml"
            }:
                missing.append(tool)
        conflicts = sum(x.status == "confirmed" for x in s.hypotheses[1:])
        if conflicts:
            missing.append("Evidence distinguishing competing explanations")
        if not c.real:
            missing.append("Independent confirmation of impact")
        if self.book.failure_class == "unknown":
            missing.append("Recognized failure signals")
        symptom = claim(
            f"{c.alerts[0].component} reported {c.alerts[0].data.get('category') or c.alerts[0].status or 'an abnormal signal'}",
            [c.alerts[0].item],
        )
        location = claim(f"First affected component is {c.node}", [c.first.item])
        self.target = c.node
        changed = [k for k, (a, b) in c.diff.items() if a != b]
        relevant = [e for e in c.changes if e.item in items]
        if relevant:
            self.target = str(relevant[-1].data.get("target") or c.node)
        draft = h.claim + " at " + c.node
        if changed:
            draft += ". Changed fields include " + ", ".join(changed)
            details = []
            for field in changed:
                if field == "log_templates":
                    continue
                old, new = c.diff[field]
                if isinstance(old, dict) and isinstance(new, dict):
                    details.extend(
                        f"{field}.{k} from {old.get(k, 'absent')} to {new.get(k, 'absent')}"
                        for k in sorted(set(old) | set(new))
                        if old.get(k) != new.get(k)
                    )
                else:
                    details.append(f"{field} from {old} to {new}")
            if details:
                draft += ". " + (", ".join(details))[:260]
        support = list(
            {
                e.id: e
                for e in items
                + ([c.good.item, c.bad.item] if changed else [])
                + (
                    [e.item for e in c.local if e.source == "read_logs"]
                    if "log_templates" in changed
                    else []
                )
            }.values()
        )
        explanation = self.ask("diagnose", {"leader": h.claim, "draft": draft}, support)
        critic = self.ask(
            "critic",
            {
                "leader": h.claim,
                "confirmed": confirmed,
                "conflicts": conflicts,
                "alternatives": [x.claim for x in s.hypotheses[1:]],
            },
            support + [c.first.item],
        )
        survived = critic.choice == "survive" and confirmed
        if not survived:
            missing.append("Independent critic confirmation")
        verified = True
        chain = [symptom, location]
        try:
            if confirmed:
                if explanation.citations or (
                    explanation.text and explanation.text != draft
                ):
                    cause = Claim(
                        text=explanation.text,
                        evidence=tuple(Citation(**r) for r in explanation.citations),
                    )
                    if not {r.id for r in h.evidence} <= {r.id for r in cause.evidence}:
                        raise ValueError()
                else:
                    cause = claim(draft, support)
                verify_claim(cause, {e.id: e for e in support})
                if survived:
                    chain.append(cause)
            for x in chain:
                verify_claim(x, self.ledger.items)
        except ValueError:
            verified = False
            missing.append("Verified causal citations")
        if self.budget.stopped:
            missing.append("Remaining investigation budget")
        missing = sorted(set(missing) | self.failures)
        sources = {i.source for i in items}
        if len(sources) < 2:
            missing.append("Independent supporting source")
        self.conf = score(
            len(sources),
            len(h.predictions) if confirmed else 0,
            survived,
            conflicts,
            float(verified),
            bool(missing),
        )
        self.missing = missing
        self.why = chain[-1].text if not missing else "Cause unresolved"
        self.retry = (
            bool(missing)
            and c.real
            and len(s.loops) < self.cfg.max_loops
            and self.budget.allow()
        )
        loops = s.loops
        if self.retry:
            loops = (*loops, ", ".join(missing))
            self.log("loop", to=STAGES[1], reason=loops[-1])
        self.log("verifier", passed=verified, confidence=self.conf.value)
        return {"claims": tuple(chain if not missing else chain[:2]), "loops": loops}

    def recommend(self, s: State):
        """Prepare an inert proposal, escalating when evidence is insufficient."""
        self.log(STAGES[3])
        b = self.book
        action = "escalate" if self.missing else b.remediation_types[0]
        if not self.c.real:
            action = "wait"
        if s.hypotheses[0].id != b.hypothesis_templates[0].id and action != "wait":
            action = "escalate"
        draft = {
            "wait": "Observe the next scheduled run",
            "escalate": "Ask the owner to review missing evidence before changing anything",
        }.get(action, b.description + " at " + self.target)
        advice = self.ask(
            "recommend", {"draft": draft, "action": action}, [self.c.first.item]
        )
        self.remedy = Remediation(
            type=action,
            target=self.target,
            proposed_patch=draft if self.missing else advice.text or draft,
            risks=[b.severity_hints.get("risk", "Regression")],
            impacted_components=[self.c.node, *self.c.radius.downstream],
            validation_plan=b.validation_templates,
            rollback=b.rollback_templates,
        )
        return {}

    def package(self, s: State):
        """Validate and persist a pending decision. This is the terminal node."""
        self.log(STAGES[4])
        b = self.budget
        usage = Usage(
            model=self.cfg.provider,
            model_version=self.cfg.model,
            prompt_versions={k: self.cfg.prompt_version for k in llm.TASKS},
            tokens_in=b.inputs,
            tokens_out=b.outputs,
            tool_calls=self.g.calls,
            duration_sec=b.elapsed,
            seed=self.cfg.seed,
        )
        p = Package(
            incident_id=self.name,
            detection=s.detection,
            evidence=list(s.evidence),
            usage=usage,
            remediation=self.remedy,
            security=Security(
                masked_items=self.ledger.masked,
                injection_flags=self.ledger.flags,
                blocked_actions=self.g.blocks,
            ),
            summary=Summary(
                what_broke=s.claims[0].text,
                where=self.c.node,
                why=self.why,
                recommended_change=self.remedy.proposed_patch,
                confidence=self.conf,
            ),
            root_cause=RootCause(
                symptom=s.claims[0].text,
                cause=self.why,
                causal_chain=list(s.claims),
                claims=list(s.claims),
                confidence=self.conf,
                missing_evidence=self.missing,
                next_best_checks=["Collect or verify " + m for m in self.missing],
            ),
            investigation=Investigation(
                hypotheses=list(s.hypotheses),
                timeline=self.c.timeline,
                blast_radius=self.c.radius,
                loops=list(s.loops),
                similar_past_incidents=self.past,
            ),
        )
        save(self.folder, p, self.steps)
        remember(self.folder, self.name, self.key)
        return {"package": p, "usage": usage, "security": p.security}

    def execute(self):
        """Compile a bounded graph without any execution edge after approval."""
        flow = StateGraph(State)
        for stage, node in zip(
            STAGES,
            [self.observe, self.probe, self.diagnose, self.recommend, self.package],
            strict=True,
        ):
            flow.add_node(stage, node)
        flow.add_edge(START, STAGES[0])
        flow.add_edge(STAGES[0], STAGES[1])
        flow.add_edge(STAGES[1], STAGES[2])
        flow.add_conditional_edges(
            STAGES[2], lambda _: STAGES[1] if self.retry else STAGES[3]
        )
        flow.add_edge(STAGES[3], STAGES[4])
        flow.add_edge(STAGES[4], END)
        return flow.compile().invoke(
            State(incident_id=self.name), {"recursion_limit": 40}
        )["package"]


def save(folder, p, steps):
    """Persist verified package and sealed replay snapshot, then render from disk."""
    from ui.report import render

    schema = json.loads((ROOT / "schemas/package.schema.json").read_text())
    jsonschema.Draft202012Validator(schema).validate(p.model_dump(mode="json"))
    body = p.model_dump_json(indent=2)
    atomic(folder / "package.json", body)
    atomic(
        folder / "trace.json",
        json.dumps(
            {
                "steps": steps,
                "snapshot": json.loads(body),
                "digest": sha256(body.encode()).hexdigest(),
            },
            indent=2,
        ),
    )
    atomic(folder / "report.html", render(folder / "package.json"))


def replay(trace: Path):
    """Validate and restore an offline snapshot into a separate replay folder."""
    data = json.loads(trace.read_text(encoding="utf8"))
    p = Package.model_validate(data["snapshot"])
    if sha256(p.model_dump_json(indent=2).encode()).hexdigest() != data["digest"]:
        raise ValueError("snapshot changed")
    folder = trace.resolve().parent / "replay"
    if folder.resolve() != folder:
        raise ValueError("unsafe replay path")
    folder.mkdir(exist_ok=True)
    atomic(
        folder / "blocked_actions.json",
        json.dumps([b.model_dump(mode="json") for b in p.security.blocked_actions]),
    )
    save(folder, p, data["steps"])
    return p


def run(source: Path, out: Path = ROOT / "out", cfg=None):
    """Investigate one directory under an exclusive per-incident lock."""
    source = source.resolve(strict=True)
    out = out.resolve()
    if out.is_relative_to(source) or source.is_relative_to(out):
        raise ValueError("input and output must be independent")
    if mask(source.name)[1]:
        raise ValueError("use a non-sensitive incident ID")
    cfg = cfg or llm.settings(yaml.safe_load((ROOT / "config.yaml").read_text()))
    out.mkdir(exist_ok=True, parents=True)
    with FileLock(
        str(out / ("." + sha256(source.name.encode()).hexdigest() + ".lock")), timeout=3
    ):
        if (out / source.name / "decision.json").exists():
            raise ValueError("archived decision exists, use a new incident ID")
        return Session(source, out, cfg).execute()
