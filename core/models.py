"""Wire contracts for the investigation, playbooks and normalized bundle."""

from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    model_validator,
)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
Objects = list[dict[str, JsonValue]]
Tool = Literal[
    "search_logs",
    "get_metric_window",
    "list_repo_files",
    "read_repo_range",
    "repo_blame",
    "list_alerts",
    "read_logs",
    "get_metrics",
    "get_run_history",
    "get_config",
    "list_changes",
    "read_repo_file",
    "list_repo_commits",
    "search_past_incidents",
]
Action = Literal[
    "code change",
    "config change",
    "infra change",
    "permission change",
    "data correction",
    "wait",
    "escalate",
]


class Bundle(Model):
    alerts: list[Annotated[dict[str, JsonValue], Field(min_length=1)]] = Field(
        min_length=1
    )
    logs: list[JsonValue] = []
    metrics: JsonValue = None
    run_history: Objects = []
    config: dict[str, str] = {}
    change_history: Objects = []
    repo: dict[str, str] = {}
    past_incidents: Objects = []


class Check(Model):
    tool: Tool
    args_template: dict[str, JsonValue]
    expect: Text


class Template(Model):
    id: Text
    statement: Text
    predictions: list[Text] = Field(min_length=1)
    checks: list[Check] = Field(min_length=1)


class Playbook(Model):
    name: Text
    version: Text
    failure_class: Text
    description: Text
    signals: list[Text]
    diagnostics: list[Check] = Field(default_factory=list)
    hypothesis_templates: list[Template] = Field(min_length=3, max_length=5)
    required_evidence: list[Text]
    tools: list[Tool]
    remediation_types: list[Action] = Field(min_length=1)
    validation_templates: list[Text] = Field(min_length=1)
    rollback_templates: list[Text] = Field(min_length=1)
    severity_hints: dict[str, JsonValue]

    @model_validator(mode="after")
    def check_templates(self) -> Self:
        """Reject ambiguous IDs and checks outside the playbook's permissions."""
        if len({h.id for h in self.hypothesis_templates}) != len(
            self.hypothesis_templates
        ):
            raise ValueError("duplicate hypothesis ID")
        if any(rule.tool not in self.tools for rule in self.diagnostics):
            raise ValueError("unauthorized diagnostic")
        for h in self.hypothesis_templates:
            if len(h.predictions) != len(h.checks) or any(
                c.tool not in self.tools for c in h.checks
            ):
                raise ValueError(
                    "each prediction needs a corresponding authorized check"
                )
        return self


class Evidence(Model):
    id: Text
    source: Text
    locator: Text
    excerpt: Text
    quarantined: bool = False
    retrieved_at: AwareDatetime
    hash: Annotated[str, Field(pattern="^[a-f0-9]{64}$")]


class Citation(Model):
    id: Text
    quote: Text


class Claim(Model):
    text: Text
    evidence: tuple[Citation, ...] = Field(min_length=1)


class Confidence(Model):
    value: float = Field(ge=0, le=1)
    band: Literal["LOW", "MEDIUM", "HIGH"]


class Summary(Model):
    what_broke: Text
    where: Text
    why: Text
    recommended_change: Text
    confidence: Confidence


class Detection(Model):
    is_real_incident: bool | None
    assessment: Literal[
        "confirmed", "recovered", "false alarm", "insufficient evidence", "unverified"
    ] = "unverified"
    candidates: Objects = Field(default_factory=list)
    other_groups: list[dict[str, str]] = Field(default_factory=list)
    failure_class: Text
    severity: Text
    severity_justification: list[Claim]
    first_affected_component: Text
    grouped_alerts: list[Text]


class Hypothesis(Model):
    id: Text
    claim: Text
    status: Literal["open", "confirmed", "rejected", "inconclusive"]
    predictions: list[Text] = Field(min_length=1)
    evidence: list[Citation]


class Radius(Model):
    upstream: list[Text]
    downstream: list[Text]


class Investigation(Model):
    hypotheses: list[Hypothesis]
    timeline: Objects
    blast_radius: Radius
    loops: list[Text]
    similar_past_incidents: list[Text]
    new_log_templates: list[str] = []


class RootCause(Model):
    symptom: Text
    cause: Text
    causal_chain: list[Claim]
    confidence: Confidence
    missing_evidence: list[Text]
    next_best_checks: list[Text]
    claims: list[Claim]


class PlanReview(Model):
    verdict: Literal[
        "aligned", "wrong_target", "missing_safeguard", "insufficient", "unavailable"
    ]
    evidence: list[Text] = Field(min_length=1)
    reference: str = ""
    plan_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class Remediation(Model):
    type: Action
    applied: Literal[False] = False
    label: Literal["PROPOSED - NOT APPLIED"] = "PROPOSED - NOT APPLIED"
    proposed_patch: Text
    target: Text
    risks: list[Text] = Field(min_length=1)
    impacted_components: list[Text] = Field(min_length=1)
    validation_plan: list[Text] = Field(min_length=1)
    rollback: list[Text] = Field(min_length=1)
    # Legacy snapshots retain their original serialized form and revision.
    review: PlanReview | None = Field(
        default=None, exclude_if=lambda review: review is None
    )

    def digest(self) -> str:
        from hashlib import sha256

        return sha256(self.model_dump_json(exclude={"review"}).encode()).hexdigest()


class Flag(Model):
    evidence: Text
    note: Text


class Block(Model):
    tool: Text
    reason: Text
    at: AwareDatetime


class Security(Model):
    masked_items: int = Field(ge=0)
    injection_flags: list[Flag]
    blocked_actions: list[Block]


Count = Annotated[int, Field(ge=0)]


class Usage(Model):
    model: Text
    model_version: Text
    digest: str = ""
    context_size: int = 0
    options: dict[str, JsonValue] = Field(default_factory=dict)
    cache_hits: int = 0
    masking_seconds: float = 0
    inference: Literal["completed", "unavailable", "unverified"] = "unverified"
    prompt_versions: dict[str, Text]
    tokens_in: Count
    tokens_out: Count
    tool_calls: Count
    duration_sec: float = Field(ge=0)
    seed: int


class Decision(Model):
    state: Literal["pending"] = "pending"
    options: tuple[
        Literal["approve"], Literal["reject"], Literal["request_more_investigation"]
    ] = ("approve", "reject", "request_more_investigation")


class Package(Model):
    schema_version: str = "1.1"
    incident_id: Text
    status: Literal["AWAITING_HUMAN_DECISION"] = "AWAITING_HUMAN_DECISION"
    summary: Summary
    detection: Detection
    investigation: Investigation
    root_cause: RootCause
    evidence: list[Evidence]
    remediation: Remediation
    security: Security
    usage: Usage
    decision: Decision = Decision()
    diagnostics: Objects = Field(default_factory=list)
    integrations: Objects = Field(default_factory=list)
    column_edges: Objects = Field(default_factory=list)
    column_impact: Objects = Field(default_factory=list)
    contract_changes: Objects = Field(default_factory=list)
    code_traces: Objects = Field(default_factory=list)
    causal_edges: Objects = Field(default_factory=list)
    coverage: Objects = Field(default_factory=list)
    facts: Objects = Field(default_factory=list)
    confidence_breakdown: Objects = Field(default_factory=list)
    inventory: Objects = Field(default_factory=list)
    ingestion_gaps: list[Text] = []

    @model_validator(mode="after")
    def verify(self) -> Self:
        """Check citations and consistent confidence at the package boundary."""
        from .verifier import target_supported, verify_claim, verify_facts

        items = {e.id: e for e in self.evidence}
        if (
            len(items) != len(self.evidence)
            or self.summary.confidence != self.root_cause.confidence
        ):
            raise ValueError("duplicate evidence or inconsistent confidence")
        from hashlib import sha256

        for e in self.evidence:
            if sha256(e.excerpt.encode()).hexdigest() != e.hash:
                raise ValueError("Invalid ledger digest")
        verify_facts(self.facts, items)
        references = [
            *(
                ref
                for records in [
                    self.column_edges,
                    self.column_impact,
                    self.contract_changes,
                    self.code_traces,
                    self.facts,
                    self.causal_edges,
                    self.coverage,
                    self.integrations,
                    self.diagnostics,
                    self.detection.candidates,
                ]
                for row in records
                for ref in row.get("evidence", [])
            ),
            *self.detection.grouped_alerts,
            *(g.get("evidence") for g in self.detection.other_groups),
            *(
                ref
                for g in self.detection.other_groups
                for ref in g.get("references", "").split()
            ),
            *self.investigation.similar_past_incidents,
            *(x.get("evidence") for x in self.investigation.timeline),
            *(flag.evidence for flag in self.security.injection_flags),
        ]
        if any(ref not in items for ref in references):
            raise ValueError("Dangling evidence reference")
        review = self.remediation.review
        change = self.remediation.type not in {"escalate", "wait"}
        if review:
            cited = {r.id for claim in self.root_cause.claims for r in claim.evidence}
            if (
                any(
                    ref not in items
                    or items[ref].quarantined
                    or any(
                        flag.evidence == ref for flag in self.security.injection_flags
                    )
                    for ref in review.evidence
                )
                or (review.reference and review.reference not in review.evidence)
                or not cited.intersection(review.evidence)
            ):
                raise ValueError("Invalid remediation evidence")
        if (
            change
            and self.schema_version != "1.1"
            and (
                not review
                or review.verdict != "aligned"
                or review.plan_digest != self.remediation.digest()
                or not review.reference
                or self.detection.assessment != "confirmed"
                or self.root_cause.missing_evidence
                or self.usage.inference != "completed"
                or not target_supported(
                    self.remediation.target, [items[ref] for ref in review.evidence]
                )
            )
        ):
            raise ValueError("Actionable change requires an evidenced plan review")
        if (
            not self.root_cause.claims
            or self.summary.what_broke != self.root_cause.symptom
            or self.summary.where != self.detection.first_affected_component
            or self.summary.why != self.root_cause.cause
            or self.summary.recommended_change != self.remediation.proposed_patch
        ):
            raise ValueError("Inconsistent package summary")
        if self.root_cause.confidence.band == "LOW" and not (
            self.root_cause.missing_evidence and self.root_cause.next_best_checks
        ):
            raise ValueError("Low confidence needs explicit gaps and follow-up checks")
        for claim in [
            *self.detection.severity_justification,
            *self.root_cause.claims,
            *self.root_cause.causal_chain,
        ]:
            verify_claim(claim, items)
        for h in self.investigation.hypotheses:
            if h.evidence or h.status in ("confirmed", "rejected"):
                verify_claim(Claim(text=h.claim, evidence=tuple(h.evidence)), items)
        return self
