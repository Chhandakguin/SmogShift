"""Stable B06 v1 transport contracts; solver contracts remain authoritative."""
from typing import Annotated, Literal
import json
from pydantic import BaseModel, ConfigDict, Field, field_validator
from smogshift.core.inputs import OptimizationInput
from smogshift.solver.contracts import Budget, Candidate, SolverPolicy, ExecutionPrefixContract, Target

Id = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ErrorDetail(Body):
    code: str
    message: str


class ErrorResponse(Body):
    error: ErrorDetail


class ImportRequest(Body):
    filename: Annotated[str, Field(min_length=1,max_length=128)]
    content_base64: Annotated[str, Field(max_length=2800000)]
    kind: Literal["worker", "task", "backlog"]
    confirmed: bool = False
    mapping: dict[str,str] | None = None
    review_token: str | None = None


class ImportResponse(Body):
    status: Literal["review_required", "validated"]
    mapping: dict[str,str]
    review_token: str
    rows: list[dict[str,str | int | float | bool | None]]


class SnapshotRequest(Body):
    inputs: OptimizationInput
    policy: SolverPolicy
    scenario_set_id: Id
    mode: Literal["deterministic","robust"] = "robust"
    seed: Annotated[int,Field(strict=True,ge=0,le=2**31-1)] = 0
    budget: Budget = Budget()
    max_targets: Annotated[int,Field(strict=True,ge=1,le=12)] = 3
    execution_prefix: ExecutionPrefixContract | None = None

    @field_validator("policy","budget","execution_prefix",mode="before")
    @classmethod
    def json_contract(cls,value,info):
        model={"policy":SolverPolicy,"budget":Budget,"execution_prefix":ExecutionPrefixContract}[info.field_name]
        return model.model_validate_json(json.dumps(value)) if isinstance(value,dict) else value


class SnapshotResponse(Body):
    snapshot_id: str
    content_sha256: str
    request_hash: str
    validation_status: Literal["validated"] = "validated"
    simulation_only: Literal[True] = True
    hypothetical: bool = False


class RunRequest(Body):
    snapshot_id: Id


class JobResult(Body):
    solver_statuses: list[str] = []
    solver_result_status: str | None = None
    plan_ids: list[str] = []
    simulation_only: bool = True
    hypothetical: bool = False
    approval_eligible: bool = False
    snapshot_id: str | None = None
    parent_snapshot_id: str | None = None
    request_hash: str | None = None
    candidate: Candidate | None = None
    metric_deltas: dict[str,int] = {}
    recommendation: None = None
    document_id: str | None = None
    official_url: str | None = None
    previous_hash: str | None = None
    retrieved_hash: str | None = None
    retrieved_at: str | None = None
    verification_status: Literal["pending"] | None = None
    text_excerpt: str | None = None
    changed: bool | None = None

    @field_validator("candidate",mode="before")
    @classmethod
    def candidate_contract(cls,value):
        return Candidate.model_validate_json(json.dumps(value)) if isinstance(value,dict) else value


class JobResponse(Body):
    job_id: str
    operation: Literal["optimization","intervention","regulatory_refresh"]
    status: Literal["queued","running","completed","partial","failed","cancelled"]
    solver_statuses: list[str] = []
    result_run_id: str | None = None
    error_code: str | None = None
    attempts: int
    result: JobResult = Field(default_factory=JobResult)


class PlanResponse(Body):
    plan_id: str
    run_id: str
    validation_status: Literal["validated_simulation"] = "validated_simulation"
    approval_eligible: Literal[False] = False
    pareto_status: str
    candidate: Candidate


class PlansResponse(Body):
    job_id: str
    plans: list[PlanResponse]


class ValidationResponse(Body):
    plan_id: str
    valid: bool
    violations: list[str]
    simulation_only: Literal[True] = True


class ApprovalRequest(Body):
    expected_request_hash: Annotated[str,Field(min_length=64,max_length=64)]
    reason: Annotated[str,Field(min_length=1,max_length=1000)]


class WageRow(Body):
    worker_id: str
    expected_pay_paise: int
    owed_pay_paise: int
    projected_retained_pay_paise: int
    capped_baseline_preserved_paise: int
    potential_income_gap_paise: int


class WageResponse(Body):
    plan_id: str
    projections: list[WageRow]
    bpr_pct: float | None
    wpr_pct: float | None
    projected_only: Literal[True] = True


class RuleOutcome(Body):
    activation: Literal["active","inactive","revoked"]
    conditional: Literal["satisfied","unresolved","not_applicable"]
    evidence: Annotated[str,Field(min_length=1,max_length=2000)]


class RegulatoryReviewRequest(Body):
    site_id: Id
    evidence_reference: Annotated[str,Field(min_length=1,max_length=2000)]
    valid_from: str
    valid_until: str
    document_hashes: dict[str,str]
    rule_outcomes: dict[str,RuleOutcome]
    coverage: dict[str,list[list[str]]]


class ReviewResponse(Body):
    review_id: str
    source_version: str
    operational_approval: Literal[False] = False


class RefreshRequest(Body):
    site_id: Id
    document_id: Id


class RegulatoryDocumentResponse(Body):
    document_id: str
    document_title: str
    official_url: str
    document_hash: str
    verification_status: str
    effective_from: str
    effective_until: str | None


class RegulatoryRuleResponse(Body):
    rule_id: str
    document_id: str
    task_category: str
    effect: str
    citation_location: str


class RegulatoryEvidenceResponse(Body):
    site_id: str
    documents: list[RegulatoryDocumentResponse]
    rules: list[RegulatoryRuleResponse]
    reviews: list[ReviewResponse]


class InterventionRequest(Body):
    snapshot_id: Id
    confirmed: Literal[True]
    kind: Literal["shift_window","suitable_zone","genuine_backlog","permissible_deadline","verified_paid_suspension"]
    target: Target
    task_id: Id | None = None
    new_earliest_slot: int | None = None
    new_end_slot: int | None = None
    new_zone_id: Id | None = None
    new_zone_eligibility: list[Literal["eligible","prohibited","review"]] | None = None
    regulatory_review_id: Id | None = None
    backlog_evidence_id: Id | None = None
    suspension_evidence_id: Id | None = None
    worker_entitlements: dict[str,int] | None = None
    intervention_cost_paise: Annotated[int,Field(strict=True,ge=0)] = 0
    evidence_mode: Literal["verified","hypothetical_simulation"]
    simulation_assumption: str | None = None

    @field_validator("target",mode="before")
    @classmethod
    def target_contract(cls,value):
        return Target.model_validate_json(json.dumps(value)) if isinstance(value,dict) else value


class IdentityResponse(Body):
    """IMP-025 read-only authenticated identity; no schema or password system."""
    actor_id: str
    organization_id: str
    roles: list[str]
