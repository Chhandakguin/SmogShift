"""B04 versioned solver policy, reproducible requests and unvalidated internal results."""
import hashlib
import json
import ortools
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator
from smogshift.core.inputs import OptimizationInput

Nonnegative = Annotated[int, Field(ge=0, le=2**63-1)]
Positive = Annotated[int, Field(gt=0, le=2**63-1)]
State = Literal["on_task", "idle_paid", "travel", "break", "off_duty"]
T = TypeVar("T")


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)


class Policy(Contract, Generic[T]):
    mode: Literal["missing", "disabled", "authorized"]
    value: T | None
    evidence: str

    @model_validator(mode="after")
    def explicit_authority(self):
        if self.mode == "authorized" and (self.value is None or not self.evidence.strip()):
            raise ValueError("Authorized policy requires value and reviewed evidence")
        if self.mode != "authorized" and self.value is not None:
            raise ValueError("Inactive policy cannot carry a value")
        if self.mode == "disabled" and not self.evidence.strip():
            raise ValueError("Disabled policy requires an explicit applicability decision")
        return self


class DutyPolicy(Contract):
    attendance: tuple[bool, ...]
    rest_zones: tuple[str, ...]
    waiting_zones: tuple[str, ...]
    working_states: tuple[State, ...]
    break_trigger_work_slots: Positive
    required_break_slots: Nonnegative


class PayPolicy(Contract):
    formula: str
    payable_states: tuple[State, ...]
    rounding: Literal["floor", "ceiling", "half_up", "exact"]
    additive_allowance_paise: Nonnegative
    allowance_evidence: str


class OvertimePolicy(Contract):
    regular_work_slots: Nonnegative
    maximum_work_slots: Positive


class WorkerPolicy(Contract):
    worker_id: str
    duty: Policy[DutyPolicy]
    pay: Policy[PayPolicy]
    outdoor_limit: Policy[Positive]
    exposure_cap_scaled: Policy[Nonnegative]
    overtime: Policy[OvertimePolicy]
    preferred_slots: Policy[tuple[int, ...]]
    comparable_history: bool


class BacklogPolicy(Contract):
    demand_id: str
    remaining_slots: Nonnegative
    consumed: bool


class TaskPolicy(Contract):
    task_id: str
    team_skills: Policy[dict[str, Positive]]
    maximum_segments: Policy[Positive]
    alternative: Policy[str]
    backlog: Policy[BacklogPolicy]
    preferred_slots: Policy[tuple[int, ...]]
    # One explicit mask per scenario. Shared first-stage variables obey their intersection.
    scenario_eligibility: Policy[dict[str, tuple[bool, ...]]]


class TravelPolicy(Contract):
    origin: str
    destination: str
    exposure_zones: tuple[str, ...]


class Target(Contract):
    b_paise: Nonnegative
    u_slots: Nonnegative
    t_score: Nonnegative


class SolverPolicy(Contract):
    version: Literal["solver-policy-v1"]
    simulation_only: bool
    discovery_floor: Target
    workers: tuple[WorkerPolicy, ...]
    tasks: tuple[TaskPolicy, ...]
    travel: tuple[TravelPolicy, ...]
    locked_assignments: tuple[tuple[str, str, int], ...]
    evidence: str


class Budget(Contract):
    discovery_seconds: float = Field(default=6.0, gt=0)
    exposure_seconds: float = Field(default=12.0, gt=0)
    fairness_seconds: float = Field(default=7.5, gt=0)
    refinement_seconds: float = Field(default=3.0, gt=0)
    validation_seconds: float = Field(default=1.5, gt=0)

    @property
    def total_seconds(self):
        return sum(self.model_dump().values())


class SolveRequest(Contract):
    # Canonical JSON prevents mutation of nested input/policy objects after binding.
    input_json: str
    policy_json: str
    mode: Literal["deterministic", "robust"]
    seed: Nonnegative
    budget: Budget = Budget()
    max_targets: Annotated[int, Field(ge=1, le=12)] = 3

    @classmethod
    def bind(cls, inputs: OptimizationInput, policy: SolverPolicy, **settings):
        return cls(input_json=json.dumps(inputs.canonical_payload(), sort_keys=True, separators=(",", ":")),
                   policy_json=json.dumps(policy.model_dump(mode="json"), sort_keys=True, separators=(",", ":")),
                   **settings)

    @property
    def fingerprint(self):
        payload = dict(request=self.model_dump(mode="json"), engine_version="b04-wave1-v1",
                       ortools_version=ortools.__version__)
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def materialize(self):
        return (OptimizationInput.model_validate_json(self.input_json),
                SolverPolicy.model_validate_json(self.policy_json))


class Slot(Contract):
    worker_id: str
    slot: int
    state: State
    zone_id: str | None
    task_id: str | None
    roles: tuple[str, ...] = ()


class Stage(Contract):
    name: str
    status: str
    incumbent: int | None
    bound: float | None
    elapsed_seconds: float
    direction: Literal["min", "max"]
    detail: str = ""


class Candidate(Contract):
    # H33 requires per-worker/scenario evidence from M, not only its scalar maximum.
    daily_reference_slots: tuple[Slot, ...] = ()
    candidate_id: str
    request_hash: str
    target: Target
    slots: tuple[Slot, ...]
    selected_tasks: tuple[str, ...]
    exposure_scaled: dict[str, dict[str, int]]
    actual_pay_paise: dict[str, int]
    capped_pay_paise: dict[str, int]
    income_loss_paise: dict[str, int]
    metrics: dict[str, int]
    stages: tuple[Stage, ...]
    validation_status: Literal["pending_independent_validation"] = "pending_independent_validation"


class TargetAttempt(Contract):
    target: Target
    candidate_id: str | None
    stages: tuple[Stage, ...]


class SolveResult(Contract):
    request_hash: str
    candidates_for_validation: tuple[Candidate, ...]
    discovery: tuple[Stage, ...]
    target_attempts: tuple[TargetAttempt, ...]
    status: str
    elapsed_seconds: float
    validation_reserve_seconds: float
    notices: tuple[str, ...]
    # Wave 1 cannot release candidates without the later independent validator.
    deliverable_candidates: tuple[()] = ()

