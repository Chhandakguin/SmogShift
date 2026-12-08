"""Shared Pydantic v2 contracts derived from V5.0, OPTIMIZATION.md, CONSTRAINTS.md, and DATABASE.md."""

from enum import StrEnum

from pydantic import BaseModel, Field, computed_field, model_validator


class ActivityState(StrEnum):
    """Mutually exclusive worker slot states (H31)."""

    ON_TASK = "on_task"
    IDLE_PAID = "idle_paid"
    TRAVEL = "travel"
    BREAK = "break"
    OFF_DUTY = "off_duty"


class SolverStatus(StrEnum):
    """CP-SAT solver status interpretation (OPTIMIZATION.md)."""

    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    UNKNOWN = "UNKNOWN"
    MODEL_INVALID = "MODEL_INVALID"


class CandidateTarget(BaseModel):
    """Adaptive candidate target tuple theta_k = (B_k, U_k, T_k) (D106, H25)."""

    target_b_paise: int = Field(ge=0, description="Capped baseline preservation floor in integer paise")
    target_u_slots: int = Field(ge=0, description="Legitimate paid-work coverage in 30-min slots")
    target_t_score: int = Field(ge=0, description="Priority-weighted task completion score")


class WageProjection(BaseModel):
    """Individual worker wage projection under D106, H23, H34, and F03 (integer paise)."""

    worker_id: str
    baseline_pay_paise: int = Field(strict=True, ge=0, le=2**63 - 1, description="Expected baseline earnings P_i in paise")
    projected_pay_paise: int = Field(strict=True, ge=0, le=2**63 - 1, description="Projected earnings A_i in paise")
    owed_pay_paise: int = Field(strict=True, ge=0, le=2**63 - 1, description="Verified owed pay in paise (H23/H34)")

    @model_validator(mode="after")
    def enforce_owed_pay(self) -> "WageProjection":
        """H23: projected earnings in paise cannot undercut verified owed pay."""
        if self.projected_pay_paise < self.owed_pay_paise:
            raise ValueError("H23: projected pay must be at least owed pay")
        return self

    @computed_field
    @property
    def capped_baseline_preserved_paise(self) -> int:
        """B_i = min(A_i, P_i) per D106."""
        return min(self.projected_pay_paise, self.baseline_pay_paise)

    @computed_field
    @property
    def income_loss_paise(self) -> int:
        """L_i = max(0, P_i - A_i) per D106."""
        return max(0, self.baseline_pay_paise - self.projected_pay_paise)


class HealthResponse(BaseModel):
    """Service health response."""

    status: str
    service: str
