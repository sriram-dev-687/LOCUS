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
    is_real_incident: bool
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


class RootCause(Model):
    symptom: Text
    cause: Text
    causal_chain: list[Claim]
    confidence: Confidence
    missing_evidence: list[Text]
    next_best_checks: list[Text]
    claims: list[Claim]


class Remediation(Model):
    type: Action
    applied: Literal[False] = False
    label: Literal["PROPOSED - NOT APPLIED"] = "PROPOSED - NOT APPLIED"
    proposed_patch: Text
    target: Text
    risks: list[Text]
    impacted_components: list[Text]
    validation_plan: list[Text]
    rollback: list[Text]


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

    @model_validator(mode="after")
    def verify(self) -> Self:
        """Check citations and consistent confidence at the package boundary."""
        from .verifier import verify_claim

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
        references = [
            *self.detection.grouped_alerts,
            *self.investigation.similar_past_incidents,
            *(x.get("evidence") for x in self.investigation.timeline),
            *(flag.evidence for flag in self.security.injection_flags),
        ]
        if any(ref not in items for ref in references):
            raise ValueError("Dangling evidence reference")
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
