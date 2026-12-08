"""Wave 2 unit and property tests for shared contracts (H31, D106, SolverStatus)."""

from hypothesis import given
from hypothesis import strategies as st

from smogshift.core.contracts import (
    ActivityState,
    CandidateTarget,
    SolverStatus,
    WageProjection,
)


def test_h31_activity_states() -> None:
    """Verify H31 mutually exclusive activity states."""
    assert {s.value for s in ActivityState} == {
        "on_task",
        "idle_paid",
        "travel",
        "break",
        "off_duty",
    }


def test_solver_statuses() -> None:
    """Verify OPTIMIZATION.md solver status enum."""
    assert {s.value for s in SolverStatus} == {
        "OPTIMAL",
        "FEASIBLE",
        "INFEASIBLE",
        "UNKNOWN",
        "MODEL_INVALID",
    }


@given(
    baseline=st.integers(min_value=0, max_value=10_000_000),
    projected=st.integers(min_value=0, max_value=10_000_000),
)
def test_d106_capped_baseline_invariant(baseline: int, projected: int) -> None:
    """Verify B_i = min(A_i, P_i) <= P_i and L_i = P_i - B_i (D106)."""
    wp = WageProjection(
        worker_id="W01",
        baseline_pay_paise=baseline,
        projected_pay_paise=projected,
        owed_pay_paise=projected,
    )
    assert wp.capped_baseline_preserved_paise == min(projected, baseline)
    assert wp.capped_baseline_preserved_paise <= baseline
    assert wp.income_loss_paise == baseline - wp.capped_baseline_preserved_paise


def test_candidate_target_non_negative() -> None:
    """Verify CandidateTarget accepts valid non-negative integer tuples."""
    ct = CandidateTarget(target_b_paise=50000, target_u_slots=16, target_t_score=100)
    assert ct.target_b_paise == 50000


def test_h23_rejects_projected_below_owed():
    import pytest
    from pydantic import ValidationError
    with pytest.raises(ValidationError, match="H23"):
        WageProjection(worker_id="W", baseline_pay_paise=100, projected_pay_paise=99, owed_pay_paise=100)
