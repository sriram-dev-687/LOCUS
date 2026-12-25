"""Five-stage LangGraph workflow. Only package artifacts are writable."""

import json
import os
from hashlib import sha256
from pathlib import Path
from time import monotonic

import httpx
import jsonschema
import yaml
from filelock import FileLock
from langgraph.graph import END, START, StateGraph

from connectors.discovery import DiscoveryBundle

from . import llm
from .aggregates import aggregate_gap
from .budget import Budget
from .confidence import score
from .correlate import Correlation, cite, claim, event
from .exploration import compare_observations, evidence_window, explore
from .export import read_responses, report_json, responses_digest
from .gateway import Gateway
from .hypotheses import investigate
from .memory import atomic, remember, signature
from .models import (
    Citation,
    Claim,
    Hypothesis,
    Investigation,
    Package,
    PlanReview,
    Remediation,
    RootCause,
    Security,
    Summary,
    Usage,
)
from .observations import ComparisonLimit, direct_failure, errors
from .playbooks import candidates, load
from .reconciliation import reconcile
from .recovery import recovery_plan
from .security import mask
from .state import State
from .verifier import target_supported, verify_claim

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("OBSERVE_DETECT", "INVESTIGATE", "DIAGNOSE", "RECOMMEND", "PACKAGE")


class Session:
    """All mutable runtime resources belong to a single invocation."""

    def __init__(
        self,
        source,
        out,
        cfg,
        on_stage=None,
        connector=None,
        deeper=False,
        isolated=False,
    ):
        self.isolated = isolated
        self.on_stage = on_stage
        self.deeper = deeper
        self.deeper_note: str | None = None
        self.budget = Budget(cfg)
        self.cfg = cfg
        self.inferred = False
        self.failures = set()
        if cfg.max_tokens > 128 and os.getenv("LOCUS_CACHE_ONLY") != "1":
            try:
                self.budget.digest = llm.preflight(cfg, force=False)
                self.budget.prepared = True
                self.budget.start = monotonic()
            except (ValueError, OSError, KeyError, TypeError, httpx.HTTPError) as exc:
                reason = (
                    str(exc)
                    if str(exc)
                    in {
                        "generation truncated",
                        "context near capacity",
                        "canary check failed",
                        "loaded context too small",
                        "Ollama model missing",
                    }
                    else "invalid or inaccessible model response"
                )
                self.failures.update(
                    {"Model review unavailable", f"Model preflight failed: {reason}"}
                )
        self.books = load(ROOT / "playbooks")
        self.steps = []
        self.queried = set()
        self.snapshot_reads = {}
        self.comparison = None
        self.name = source.name
        self.bundle = (
            connector
            if connector is not None
            else DiscoveryBundle(
                source,
                memory=None if isolated else out,
                max_log_lines=cfg.max_log_lines,
                max_log_bytes=cfg.max_log_bytes,
            )
        )
        if isinstance(self.bundle, DiscoveryBundle):
            self.bundle.flags = cfg.integrations
        self.g = Gateway(self.bundle, out, self.name)
        self.folder = self.g.audit.parent
        self.ledger = self.g.ledger
        from integrations.masking import Masker

        self.ledger.masker = Masker(cfg.integrations, cfg.mask_allowlist)
        self.retry = False
        self.ingestion_gaps: list[str] = []

    def log(self, step, **fields):
        """Record a sanitized event with cumulative usage."""
        if self.on_stage and step in STAGES:
            self.on_stage(step)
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
        if not args and tool in self.snapshot_reads:
            return self.snapshot_reads[tool]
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
        clean = tuple(r for r in rows if r.id not in flags)
        if not args and isinstance(self.bundle, DiscoveryBundle):
            self.snapshot_reads[tool] = clean
        return clean

    def ask(self, role, context, items):
        """Request constrained interpretation without granting access to dispatch."""
        if "Model review unavailable" in self.failures:
            return llm.Advice(choice="unavailable")
        safe = [e for e in items if not e.quarantined]
        result = llm.advise(self.cfg, role, context, safe, self.budget)
        if result.choice != "unavailable":
            self.inferred = True
        self.log(
            "model",
            role=role,
            evidence=[r["id"] for r in llm.facts(safe)],
            reference=result.reference,
            choice=result.choice
            if result.choice
            in [*context.get("choices", []), "survive", "refute", "unavailable"]
            else "",
            version=self.cfg.prompt_version,
        )
        if result.choice == "unavailable":
            self.failures.add("Model review unavailable")
            self.failures.update(self.budget.gaps)
        return result

    def observe(self, s: State):
        """Ingest related observations and select a class."""
        self.log(STAGES[0], isolated=self.isolated)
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
        org = (
            {}
            if self.isolated
            else yaml.safe_load((ROOT / "org_context.yaml").read_text(encoding="utf8"))
        )
        self.c = Correlation(events, {})
        self.balance = reconcile(self.c)
        self.origin = self.balance.writer.component if self.balance else self.c.node
        self.radius = self.c.radius_for(self.origin)
        self.window = evidence_window(self.c, self.balance)
        from integrations.analysis import analyze

        analyze(self, org)
        choices = candidates(self.books, self.c.local + self.c.alerts, self.c)
        self.aggregate = aggregate_gap(self.c)
        if (self.balance or self.aggregate) and "quality" not in choices:
            choices = ["quality", *choices]
        if choices == ["unknown"] and self.c.real is True:
            choices = list(self.books)
        pick = self.ask(
            "classify",
            {
                "choices": choices,
                "component": self.c.node,
                "changed": [k for k, (old, new) in self.c.diff.items() if old != new],
            },
            [self.ledger.items[r.id] for r in self.aggregate.hypothesis.evidence]
            if self.aggregate
            else self.window
            if self.balance
            else [self.c.seed.item, self.c.first.item]
            + [
                e.item
                for e in self.c.changes + self.c.local
                if e.status in {"error", "failed"} or e in self.c.changes
            ][:5],
        ).choice
        if pick not in choices:
            pick = "unknown" if "unknown" in choices else choices[0]
        self.book = self.books[pick if pick in choices else choices[0]]
        self.log("playbook", name=self.book.failure_class, version=self.book.version)
        self.assess_groups(org)
        from .reasoning import analyze as check_path

        verified, self.path_gaps = check_path(self.c, self.balance)
        self.analysis.update(verified)
        self.key = signature(self.c, self.book)
        return {
            "detection": self.c.detect(self.book, self.origin),
            "evidence": tuple(self.ledger.items.values()),
        }

    def assess_groups(self, org):
        """Triage independent groups without mixing evidence into the lead diagnosis."""
        for group, (_, members) in zip(self.c.others, self.c.secondary, strict=True):
            if group["assessment"] != "requires investigation":
                continue
            if not self.budget.allow():
                group["assessment"] = "budget exhausted"
                continue
            c = Correlation(members, org)
            choices = candidates(self.books, c.local + c.alerts, c)
            book = self.books[choices[0]]
            group.update(
                assessment=c.assessment,
                severity=c.detect(book).severity,
                first=c.node,
                family=book.failure_class,
            )
            if not c.real:
                continue
            ids = {e.item.id for e in members}

            def scoped(tool, scope=ids, **args):
                return [e for e in self.read(tool, **args) if e.id in scope]

            checks = investigate(book, c, scoped)
            leader = checks[0]
            group["cause"] = "Cause unresolved"
            if (
                leader.status == "confirmed"
                and not any(h.status == "confirmed" for h in checks[1:])
                and c.good
                and c.bad
                and leader.id == book.hypothesis_templates[0].id
                and len({self.ledger.items[r.id].source for r in leader.evidence}) >= 2
                and book.failure_class != "unknown"
                and not getattr(self.bundle, "truncations", [])
            ):
                observations = [self.ledger.items[r.id] for r in leader.evidence]
                verdict = self.ask(
                    "critic",
                    {
                        "choices": ["survive", "refute"],
                        "leader": leader.claim,
                        "confirmed": True,
                        "predictions": leader.predictions,
                    },
                    observations,
                )
                if verdict.choice == "survive":
                    verify_claim(claim(leader.claim, observations), self.ledger.items)
                    group.update(
                        cause=leader.claim,
                        references=" ".join(r.id for r in leader.evidence),
                    )
            self.log("secondary", group=group)

    def probe(self, s: State):
        """Run paired checks, then gather independent corroboration on retries."""
        c = self.c
        self.log(
            STAGES[1],
            diff=c.diff,
            templates={k: sorted(v) for k, v in c.templates.items()},
            new_log_templates=c.new_log_templates,
            iteration=len(s.loops),
        )
        if not s.loops:
            self.past = (
                []
                if self.isolated
                else [
                    e.id
                    for e in self.read("search_past_incidents", signature=self.key)
                    if event(e).data.get("incident_id") != self.name
                ]
            )
            from .predicates import signals

            self.diagnostics = signals(self.book, c, self.read)
            self.log("diagnostics", results=self.diagnostics)
            templates = {
                t.id: {"statement": t.statement, "predictions": t.predictions}
                for t in self.book.hypothesis_templates
            }
            if self.balance:
                templates["record_balance"] = {
                    "statement": self.balance.summary,
                    "predictions": [
                        "Compare input, received, discarded and committed records to isolate the loss."
                    ],
                }
            proposed = self.ask(
                "hypotheses",
                {"choices": list(templates), "templates": templates},
                self.window,
            )
            self.log("opened", ids=list(templates), priority=proposed.choice)
            self.priority_id = proposed.choice
        if s.loops or (self.deeper and self.deeper_note is None):
            # Broaden a sparse change window or run a human-requested deeper pass.
            commits = self.read("list_repo_commits")
            self.read("get_metrics")
            self.extra = commits
            note = explore(
                self,
                s.loops[-1] if s.loops else "Human requested deeper investigation",
                exhaustive=self.deeper,
            )
            if self.deeper and note and self.deeper_note is None:
                self.deeper_note = note
        hypotheses = investigate(
            self.book, c, self.read, getattr(self, "extra", ()), self.balance
        )
        try:
            self.finding = (
                self.aggregate
                if self.aggregate and self.book.failure_class == "quality"
                else direct_failure(c, self.book.failure_class)
            )
        except ComparisonLimit:
            self.finding = None
            self.failures.add("Too many possible matches; narrow the incident window")
        if self.finding:
            hypotheses.insert(0, self.finding.hypothesis)
        if self.balance and self.balance.finding:
            self.finding = self.balance.finding
            hypotheses.insert(0, self.finding.hypothesis)
        if self.balance:
            hypotheses.extend(self.balance.alternatives())
        if c.real and not any(h.status == "confirmed" for h in hypotheses):
            hypotheses.sort(key=lambda h: (-len(h.evidence), h.id != self.priority_id))
            if self.balance:
                hypotheses.insert(
                    0,
                    Hypothesis(
                        id="record_balance",
                        claim=self.balance.summary
                        + " The loss mechanism is unconfirmed.",
                        status="inconclusive",
                        predictions=[self.balance.check],
                        evidence=[cite(item) for item in self.balance.support()],
                    ),
                )
            if not s.loops:
                self.comparison = compare_observations(self)
            if self.comparison:
                hypotheses.append(self.comparison)
        hypotheses.sort(key=lambda h: h.status == "rejected")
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
        items = (
            [self.ledger.items[r.id] for r in h.evidence]
            if h.status != "rejected"
            else []
        )
        confirmed = h.status == "confirmed"
        missing = sorted(self.failures) + self.path_gaps
        self.ingestion_gaps = [
            f"Log truncated at {mask(t['locator'])[0]} ({t['reason']}: read {t['lines_read']} lines / {t['bytes_read']} bytes, limit {t['limit']})"
            for t in getattr(self.bundle, "truncations", [])
        ]
        self.ingestion_gaps.extend(getattr(self.bundle, "gaps", []))
        if self.c.unlinked and not self.c.bad:
            self.ingestion_gaps.append(
                "Dependency evidence linking the alert to separate failures at "
                + ", ".join(self.c.unlinked[:6])
            )
        missing.extend(self.ingestion_gaps)
        missing.extend(f + " masking unavailable" for f in self.ledger.masker.failures)
        if not self.balance and not self.finding and not (c.good and c.bad):
            missing.append("Paired successful and failed runs")
        if (
            not self.finding
            and confirmed
            and h.id != self.book.hypothesis_templates[0].id
        ):
            missing.append(
                "Direct evidence linking the alternative cause to the symptom"
            )
        if self.balance and not self.balance.finding:
            missing.append(self.balance.check)
        elif not confirmed:
            missing.append("A fully confirmed hypothesis")
        for tool in [] if self.finding or self.balance else self.book.required_evidence:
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
        if len(c.competing_roots) > 1:
            missing.append("Evidence distinguishing competing upstream failures")
        if not c.real:
            missing.append("Independent confirmation of impact")
        if self.book.failure_class == "unknown":
            missing.append("Recognized failure signals")
        symptom = claim(
            f"{c.alerts[0].component} reported {c.alerts[0].data.get('category') or c.alerts[0].status or 'an abnormal signal'}",
            [c.alerts[0].item],
        )
        failures, total = c.seed.data.get("failed_jobs"), c.seed.data.get("jobs")
        if type(failures) is int and type(total) is int and 0 < failures <= total:
            symptom = claim(
                f"{c.seed.component} reported {failures} of {total} jobs failed.",
                [c.seed.item],
            )
        observed = errors(c)
        location = claim(f"First observed problem at {c.node}", [c.first.item])
        if len(c.competing_roots) > 1:
            location = claim(
                "Multiple upstream failures; no unique cause established",
                [e.item for e in c.competing_roots.values()],
            )
        elif observed:
            observation = next(
                (e for e in observed if e.data.get("exception_type")), observed[0]
            )
            location = claim(
                f"Observed at {c.node}: "
                + observation.data["message"][:175].replace('"', "'"),
                [observation.item],
            )
        if self.balance:
            symptom = claim(
                self.balance.summary, [e.item for e in self.balance.records]
            )
            location = claim(
                f"Observed at {self.origin}: {self.balance.actual} records written versus "
                f"{self.balance.expected} in the source snapshot.",
                [self.balance.writer.item, self.balance.source.item],
            )
        self.target = self.origin
        changed = [
            k
            for k, (a, b) in c.diff.items()
            if a != b
            and k != "log_templates"
            and (self.book.failure_class != "contract" or k == "schema")
            and (not self.finding or k == "data_profile")
        ]
        relevant = [e for e in c.changes if e.item in items]
        if relevant:
            self.target = str(relevant[-1].data.get("target") or c.node)
            if "[MASKED]" in self.target:
                self.target = c.node
            if self.book.failure_class in {
                "sql",
                "application",
            } and self.target.lower().endswith((".md", ".txt")):
                missing.append("A change to executable code, not just documentation")
        draft = (
            h.claim
            if (self.balance or self.aggregate) and self.origin in h.claim
            else h.claim + " at " + self.origin
        )
        if self.book.failure_class == "auth" and "iam" in changed:
            before, after = c.diff["iam"]
            if (
                isinstance(before, dict)
                and isinstance(after, dict)
                and before.get("scope")
                and before.get("scope") != after.get("scope")
            ):
                draft = f"The service identity's access scope changed at {c.node}"
        if changed:
            draft += ". Changed fields include " + ", ".join(changed)
            details = []
            for field in changed:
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
                e.id: e for e in items + ([c.good.item, c.bad.item] if changed else [])
            }.values()
        )

        if (
            confirmed
            and observed
            and not self.balance
            and self.book.failure_class != "unknown"
        ):
            sample = next(
                (e for e in observed if e.item in items),
                next(
                    (e for e in observed if e.data.get("exception_type")), observed[0]
                ),
            )
            if sample.item not in support:
                support.append(sample.item)
            draft += ". Observed error: " + sample.data["message"][:175].replace(
                '"', "'"
            )
            if self.book.failure_class == "application":
                for hit in c.code:
                    if (
                        hit.get("patch")
                        and sample.item.id in hit["evidence"]
                        and any(
                            change.item.id in hit["evidence"] for change in c.changes
                        )
                    ):
                        support.extend(
                            self.ledger.items[k]
                            for k in hit["evidence"]
                            if self.ledger.items[k] not in support
                        )
                        line = next(
                            (
                                s[1:].strip()
                                for s in hit["patch"].splitlines()
                                if s.startswith("-") and not s.startswith("---")
                            ),
                            "",
                        )
                        if line:
                            draft += f". Changed code in {hit['function']}: " + line[
                                :125
                            ].replace('"', "'")
                        break
        from .verifier import verify_facts

        verify_facts(self.analysis["facts"], self.ledger.items)
        survived = False
        comparisons = (
            {"reconciliation": self.balance.comparisons} if self.balance else {}
        )
        review_attempted = confirmed and not missing
        if confirmed and not missing and self.balance:
            # A blind second opinion: do not put our proposed mechanism,
            # computed ID sets or counterfactual in the critic's request.
            critic = self.ask(
                "critic",
                {
                    "choices": ["cursor_gap", "write_filter", "insufficient"],
                    "observation": self.balance.summary,
                },
                self.balance.support(),
            )
            survived = (
                critic.choice == h.id
                and not conflicts
                and any(
                    e.item.id == critic.reference for e in self.balance.observations
                )
            )
            if (
                not survived
                and critic.choice in {"cursor_gap", "write_filter"}
                and critic.choice != h.id
            ):
                stages = {
                    "cursor_gap": "pagination",
                    "write_filter": "pre-write filtering",
                }
                missing.append(
                    f"Reconciliation indicates {stages[h.id]}, but the critic selected "
                    f"{stages[critic.choice]}. The loss mechanism remains unconfirmed."
                )
                self.balance.check = (
                    "Compare each missing ID with the returned pages and discard log. "
                    "An ID never fetched cannot have been discarded during writing."
                )
        elif confirmed and not missing:
            critic = self.ask(
                "critic",
                {
                    "choices": ["survive", "refute"],
                    "leader": draft,
                    "rivals": [
                        x.claim for x in s.hypotheses[1:] if x.status == "confirmed"
                    ],
                    "path": self.analysis["causal_edges"][:6],
                    "confirmed": confirmed,
                    "conflicts": conflicts,
                    "predictions": h.predictions,
                },
                # The operational prediction compares the failure to the
                # alert time; the failed run alone cannot establish that.
                support
                + ([c.seed.item, c.first.item] if self.finding else [c.first.item]),
            )
            survived = critic.choice == "survive" and not conflicts
        elif not s.loops:
            options = [
                "Run history",
                "Change history",
                "Dependency graph",
                "Service metrics",
                "Application logs",
                "Alert status",
            ]
            review = self.ask(
                "investigate",
                {"choices": options, "missing": missing},
                self.window,
            )
            if review.choice in options:
                self.priority = review.choice
        if confirmed and survived:
            explanation = self.ask(
                "diagnose",
                {
                    "choices": ["supported", "unsupported"],
                    **comparisons,
                    "leader": draft,
                    "predictions": h.predictions,
                },
                support,
            )
            if explanation.choice != "supported" and not explanation.citations:
                survived = False
        else:
            explanation = llm.Advice()
        if review_attempted and not survived:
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
        from .reasoning import families

        sources = families(items) if confirmed else set()
        if self.finding and self.finding.corroboration:
            sources.add(self.finding.corroboration)
        if confirmed and len(sources) < 2:
            missing.append("Independent supporting source")
        self.analysis["confidence_breakdown"] = [
            {
                "independent_families": sorted(sources),
                "critic": survived,
                "verified": verified,
                "conflicts": conflicts,
                "gaps": missing,
                "next": "Collect missing sources and verify the temporal path"
                if missing
                else "Review the cited comparisons",
            }
        ]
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
            and not (review_attempted and not survived)
            and c.real is not False
            and c.assessment != "recovered"
            and len(s.loops) < self.cfg.max_loops
            and self.budget.allow()
        )
        loops = s.loops
        if self.deeper_note and self.deeper_note not in loops:
            loops = (*loops, self.deeper_note)
        if self.retry:
            loops = (*loops, ", ".join(missing))
            self.log("loop", to=STAGES[1], reason=loops[-1])
        self.log("verifier", passed=verified, confidence=self.conf.value)
        result = {"claims": tuple(chain if not missing else chain[:2]), "loops": loops}
        if self.balance and self.balance.finding and missing and not self.retry:
            provisional = h.model_copy(
                update={
                    "status": "inconclusive",
                    "claim": "Unconfirmed explanation: " + h.claim,
                }
            )
            result["hypotheses"] = (provisional, *s.hypotheses[1:])
        return result

    def recommend(self, s: State):
        """Prepare an inert proposal, escalating when evidence is insufficient."""
        self.log(STAGES[3])
        b = self.book
        action = "escalate" if self.missing else b.remediation_types[0]
        if self.finding and not self.missing:
            action = self.finding.action
        if (
            action == "infra change"
            and not self.finding
            and any(
                r["field"]
                in {
                    "config.max_connections",
                    "config.pool_size",
                    "config.connection_timeout",
                }
                for r in self.analysis.get("facts", [])
            )
        ):
            action = "config change"
        if self.c.assessment in {"false alarm", "recovered"}:
            action = "wait"
        if (
            not self.finding
            and s.hypotheses[0].id != b.hypothesis_templates[0].id
            and action != "wait"
        ):
            action = "escalate"
        draft = {
            "wait": "Observe the next scheduled run",
            "escalate": "Ask the owner to review missing evidence before changing anything",
        }.get(action, b.description + " at " + self.target)
        if self.finding and not self.missing:
            draft = self.finding.proposal
        elif self.balance and self.missing:
            draft = "Keep publication on hold. " + self.balance.check
        extra_refs = []
        if not self.missing:
            if (
                b.failure_class == "contract"
                and not self.finding
                and action == "code change"
            ):
                schema = [
                    r
                    for r in self.analysis.get("facts", [])
                    if r["field"].startswith("schema.") and r["field"] in self.why
                ]
                if schema:
                    fields = ", ".join(r["field"] for r in schema[:4])
                    draft = (
                        f"At {self.target}, version the mapping for {fields}. "
                        "Keep the existing reader contract until both formats pass compatibility checks. "
                        "Isolate values that cannot be represented losslessly; never silently coerce them."
                    )
            hit = next(
                (
                    r
                    for r in self.c.code
                    if r.get("patch")
                    and any(e.item.id in r["evidence"] for e in self.c.changes)
                    and any(e.item.id in r["evidence"] for e in errors(self.c))
                ),
                None,
            )
            if hit and action == "code change" and not self.balance:
                self.target = hit["file"]
                draft = "PROPOSED - NOT APPLIED\n" + hit["patch"]
                extra_refs.extend(hit["evidence"])
            elif not self.finding and action in {
                "config change",
                "permission change",
                "infra change",
            }:
                for row in self.analysis.get("facts", []):
                    field = row["field"].split(".")[0]
                    if (
                        field == ("iam" if action == "permission change" else "config")
                        and row["field"] in self.why
                    ):
                        draft += f". Restore {row['field']} from {row['new']} to {row['old']}"
                        extra_refs.extend(row["evidence"])
            elif action == "data correction" and not self.finding:
                draft += ". Isolate affected rows, verify the source and preserve a recovery copy before correction. Reconcile counts before release."
        policy = self.c.org.get("tables", {}).get(self.c.seed.component, {})

        def plan(kind, proposal):
            steps = recovery_plan(
                b,
                self.origin,
                self.target,
                kind,
                self.radius.downstream,
                self.balance,
                bool(self.missing) or kind == "escalate",
                package_context={
                    "facts": self.analysis.get("facts", []),
                    "cause": self.why,
                    "proposal": proposal,
                    "assessment": self.c.assessment,
                    "sla_minutes": policy.get("sla_minutes"),
                },
            )
            return Remediation(
                type=kind,
                target=self.target,
                proposed_patch=proposal,
                impacted_components=[self.origin, *self.radius.downstream],
                **steps,
            )

        self.remedy = plan(action, draft)
        if action in {"wait", "escalate"}:
            return {}
        refs = dict.fromkeys(
            [
                *extra_refs,
                *(r.id for claim in reversed(s.claims) for r in claim.evidence),
            ]
        )
        items = [
            self.ledger.items[k] for k in refs if not self.ledger.items[k].quarantined
        ]
        if not items:
            self.remedy = plan(
                "escalate", "Request unflagged evidence for the proposed target."
            )
            return {}
        candidate = self.remedy
        if not target_supported(self.target, items):
            verdict = llm.Advice(choice="wrong_target")
        elif len(candidate.model_dump_json().encode()) > 3900 or len(self.why) > 700:
            verdict = llm.Advice(choice="insufficient")
        else:
            verdict = self.ask(
                "review_plan",
                {
                    "choices": [
                        "aligned",
                        "wrong_target",
                        "missing_safeguard",
                        "insufficient",
                    ],
                    "cause": self.why,
                    "proposal": candidate.model_dump(mode="json"),
                },
                items,
            )
        reference = (
            verdict.reference
            if verdict.reference in {r["id"] for r in llm.facts(items)}
            else ""
        )
        result = verdict.choice
        if result == "aligned" and not reference:
            result = "insufficient"
        if result != "aligned":
            self.remedy = plan(
                "escalate",
                "Withhold the change. Review the proposed target, evidence and recovery safeguards with the owner.",
            )
        review = PlanReview(
            verdict=result,
            reference=reference,
            evidence=[i.id for i in items],
            plan_digest=candidate.digest(),
        )
        self.remedy = self.remedy.model_copy(update={"review": review})
        self.log(
            "plan_review", verdict=result, reference=reference, evidence=review.evidence
        )
        return {}

    def package(self, s: State):
        """Validate and persist a pending decision. This is the terminal node."""
        self.log(STAGES[4])
        b = self.budget
        from integrations.base import invoke

        for name, dist in [
            ("presidio", "presidio-analyzer"),
            ("detect_secrets", "detect-secrets"),
        ]:
            _, meta = invoke(
                name,
                dist,
                self.cfg.integrations.get(name),
                self.ledger.masker.result,
                name,
            )
            self.analysis["integrations"].append(meta)
        usage = Usage(
            model=self.cfg.provider,
            model_version=self.cfg.model,
            digest=b.digest,
            context_size=self.cfg.num_ctx,
            cache_hits=b.cached,
            masking_seconds=self.ledger.masker.seconds,
            options={
                "roles": self.cfg.role_limits,
                "temperature": 0,
                "seed": self.cfg.seed,
                "think": False,
                "keep_alive": self.cfg.keep_alive,
            },
            inference="completed"
            if self.inferred and "Model review unavailable" not in self.failures
            else "unavailable",
            prompt_versions={k: self.cfg.prompt_version for k in llm.TASKS},
            tokens_in=b.inputs,
            tokens_out=b.outputs,
            tool_calls=self.g.calls,
            duration_sec=b.elapsed,
            seed=self.cfg.seed,
        )
        p = Package(
            schema_version="1.2",
            incident_id=self.name,
            detection=self.c.detect(self.book, self.origin),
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
                where=self.origin,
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
                next_best_checks=(
                    [self.balance.check]
                    if self.balance and self.missing
                    else (
                        [f"Check {self.priority.lower()} first"]
                        if self.missing and hasattr(self, "priority")
                        else []
                    )
                    + ["Collect or verify " + m for m in self.missing]
                ),
            ),
            investigation=Investigation(
                hypotheses=list(s.hypotheses),
                timeline=self.c.timeline,
                blast_radius=self.radius,
                loops=list(s.loops),
                similar_past_incidents=self.past,
                new_log_templates=self.c.new_log_templates,
            ),
            diagnostics=self.diagnostics,
            **self.analysis,
            inventory=getattr(self.bundle, "inventory", []),
            ingestion_gaps=self.ingestion_gaps,
        )
        stages = [stage for stage in self.steps if stage["step"] in STAGES]
        for index, stage in enumerate(stages):
            end = (
                stages[index + 1]["at_sec"]
                if index + 1 < len(stages)
                else usage.duration_sec
            )
            stage["duration_sec"] = round(end - stage["at_sec"], 4)
        save(self.folder, p, self.steps, b.replies)
        remember(self.folder, self.name, self.key)
        from .memory import extras

        extras(self.folder, p, self.key)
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


def save(folder, p, steps, responses=None):
    """Persist verified package and sealed replay snapshot, then render from disk."""
    from ui.approval import render_approval
    from ui.report import render

    from .approval import build_approval

    schema = json.loads((ROOT / "schemas/package.schema.json").read_text())
    jsonschema.Draft202012Validator(schema).validate(p.model_dump(mode="json"))
    body = p.model_dump_json(indent=2)
    snapshot = json.loads(body)
    trace = {
        "steps": steps,
        "snapshot": snapshot,
        "digest": sha256(body.encode()).hexdigest(),
    }
    if responses is not None:
        trace["responses_digest"] = responses_digest(responses)
        atomic(folder / "responses.json", json.dumps(responses, indent=2))
    atomic(folder / "package.json", body)
    atomic(folder / "trace.json", json.dumps(trace, indent=2))
    atomic(folder / "report.json", report_json(snapshot, trace, responses))
    approval = build_approval(p)
    atomic(folder / "approval.json", json.dumps(approval, ensure_ascii=False, indent=2))
    atomic(folder / "approval.html", render_approval(approval))
    atomic(folder / "report.html", render(folder / "package.json"))


def replay(trace: Path):
    """Validate and restore an offline snapshot into a separate replay folder."""
    data = json.loads(trace.read_text(encoding="utf8"))
    p = Package.model_validate(data["snapshot"])
    # Verify the exact stored fields, including snapshots predating new optional fields.
    original = json.dumps(data["snapshot"], ensure_ascii=False, indent=2)
    if sha256(original.encode()).hexdigest() != data["digest"]:
        raise ValueError("snapshot changed")
    folder = trace.resolve().parent / "replay"
    if folder.resolve() != folder:
        raise ValueError("unsafe replay path")
    folder.mkdir(exist_ok=True)
    atomic(
        folder / "blocked_actions.json",
        json.dumps([b.model_dump(mode="json") for b in p.security.blocked_actions]),
    )
    replies = None
    if "responses_digest" in data and trace.with_name("responses.json").is_file():
        replies = read_responses(trace.parent, data)
    save(folder, p, data["steps"], replies)
    return p


def run(
    source: Path,
    out: Path = ROOT / "out",
    cfg=None,
    *,
    on_stage=None,
    create_only=False,
    connector=None,
    deeper=False,
    isolated=False,
):
    """Investigate one directory under an exclusive per-incident lock."""
    if isolated:
        if os.getenv("LOCUS_RESPONSE_CACHE") or os.getenv("LOCUS_CACHE_ONLY") == "1":
            raise ValueError(
                "Isolated runs require live inference. Unset LOCUS_RESPONSE_CACHE and LOCUS_CACHE_ONLY."
            )
        create_only = True
    source = source.resolve(strict=True)
    if source.is_file() and source.suffix.lower() == ".zip":
        from tempfile import TemporaryDirectory

        from connectors.transport import MAX_BYTES, stage, unpack_zip

        if source.stat().st_size > MAX_BYTES or source.stat().st_nlink != 1:
            raise ValueError("Archive exceeds limit or is linked")
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / source.name
            stage(folder, unpack_zip(source.read_bytes()))
            return run(
                folder,
                out,
                cfg,
                on_stage=on_stage,
                create_only=create_only,
                isolated=isolated,
            )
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
        if create_only and (out / source.name).exists():
            raise FileExistsError("report ID already in use")
        if (out / source.name / "decision.json").exists():
            raise ValueError("archived decision exists, use a new incident ID")
        return Session(
            source,
            out,
            cfg,
            on_stage=on_stage,
            connector=connector,
            deeper=deeper,
            isolated=isolated,
        ).execute()
