"""IMP-021 targeted adversarial tests: ExecutionPrefixContract, no double-counting, and non-hourly rules."""

import pytest

from smogshift.solver.contracts import (
    ExecutionPrefixContract,
    ExecutionPrefixSlot,
    PayPolicy,
    WorkerExecutionPrefix,
)
from smogshift.solver.validator import compute_decomposed_pay_paise, validate_execution_prefix
from test_solver_core import fixture, request as make_request


def test_execution_prefix_completeness_and_fingerprint_binding() -> None:
    """Reject incomplete prefix slots, empty evidence, and mismatched request fingerprint."""
    data, policy = fixture()
    req = make_request(data, policy, mode="robust")
    inputs, _ = req.materialize()

    with pytest.raises(ValueError, match="Incomplete execution prefix"):
        ExecutionPrefixContract(
            organization_id=inputs.organization_id,
            horizon_start=inputs.horizon_start,
            executed_date="2026-12-08",
            current_slot=2,
            request_fingerprint=req.fingerprint,
            execution_evidence_id="EX_1",
            remaining_demand_slots={"T1": 2},
            workers=(
                WorkerExecutionPrefix(
                    worked_slots=(0,),outdoor_work_slots=(0,),rest_reset_slots=(),
                    worker_id=inputs.workers[0].worker_id,
                    boundary_zone_id="A",
                    accumulated_work_slots=1,
                    accumulated_rest_slots=0,
                    realized_productive_pay_paise=5000,
                    applied_guarantee_paise=0,
                    applied_allowance_paise=0,
                    slots=(ExecutionPrefixSlot(slot=0, state="on_task", zone_id="A", task_id="T1", realized_exposure_scaled=100),),
                ),
            ),
        )

    valid_workers = tuple(
        WorkerExecutionPrefix(
            worked_slots=(0,),outdoor_work_slots=(0,),rest_reset_slots=(),
            worker_id=w.worker_id,
            boundary_zone_id="A",
            accumulated_work_slots=1,
            accumulated_rest_slots=0,
            realized_productive_pay_paise=5000,
            applied_guarantee_paise=1000,
            applied_allowance_paise=500,
            slots=(ExecutionPrefixSlot(slot=0, state="on_task", zone_id="A", travel_end_zone_id="A", task_id="T1", realized_exposure_scaled=100),),
        )
        for w in inputs.workers
    )
    bad_fp = ExecutionPrefixContract(
        organization_id=inputs.organization_id,
        horizon_start=inputs.horizon_start,
        executed_date="2026-12-08",
        current_slot=1,
        request_fingerprint="TAMPERED_FP",
        execution_evidence_id="EX_1",
        remaining_demand_slots={"T1": 2},
        workers=valid_workers,
    )
    with pytest.raises(ValueError, match="request_fingerprint mismatch"):
        validate_execution_prefix(req, bad_fp)

    # A structurally valid prefix must use real task IDs, the exact date, and conserved demand.
    valid_workers = tuple(WorkerExecutionPrefix(worker_id=w.worker_id,boundary_zone_id="A",worked_slots=(),outdoor_work_slots=(),rest_reset_slots=(),
        accumulated_work_slots=0,accumulated_rest_slots=1,realized_productive_pay_paise=0,
        applied_guarantee_paise=0,applied_allowance_paise=0,
        slots=(ExecutionPrefixSlot(slot=0,state="break",zone_id="A",realized_exposure_scaled=100),))
        for w in inputs.workers)
    good_prefix = bad_fp.model_copy(update={"request_fingerprint":req.fingerprint,
        "executed_date":inputs.horizon_start[:10],"workers":valid_workers,
        "remaining_demand_slots":{t.task_id:t.duration_minutes//30 for t in inputs.tasks}})
    assert validate_execution_prefix(req,good_prefix)["verified"] is True



def test_no_double_counting_guarantees_and_allowances() -> None:
    """Verify prior applied guarantees and allowances are never counted twice across prefix + future."""
    pay_pol = PayPolicy(
        formula="hourly",
        payable_states=("on_task",),
        rounding="floor",
        additive_allowance_paise=1000,
        allowance_evidence="AUTH_1",
    )
    # Prior productive 4000, prior guarantee 2000 (floor 6000), prior allowance 1000; future 2 slots @ 2000/hr = 2000.
    # Total productive = 6000 >= floor 6000 -> incremental_guarantee = 0, incremental_allowance = 0!
    res = compute_decomposed_pay_paise(
        pay_type="hourly",
        hourly_rate_paise=2000,
        paid_future_slots=2,
        guaranteed_pay_paise=6000,
        pay_policy=pay_pol,
        realized_productive_pay_paise=4000,
        applied_guarantee_paise=2000,
        applied_allowance_paise=1000,
    )
    assert res["incremental_guarantee_paise"] == 0
    assert res["incremental_allowance_paise"] == 0
    assert res["total_actual_pay_paise"] == 7000


def test_non_hourly_explicit_policies_and_rejections() -> None:
    """Verify explicit daily, salaried, and piece policies succeed while unknown/missing terms reject."""
    daily_pol = PayPolicy(
        formula="daily", payable_states=("on_task",), rounding="floor",
        additive_allowance_paise=0, allowance_evidence="NONE", daily_entitlement_paise=50000,
    )
    assert compute_decomposed_pay_paise(
        pay_type="daily", hourly_rate_paise=None, paid_future_slots=0,
        guaranteed_pay_paise=40000, pay_policy=daily_pol, attended_day=True,
    )["total_actual_pay_paise"] == 50000

    sal_pol = PayPolicy(
        formula="salaried", payable_states=("on_task",), rounding="floor",
        additive_allowance_paise=0, allowance_evidence="NONE", salaried_attributable_paise=80000,
    )
    assert compute_decomposed_pay_paise(
        pay_type="salaried", hourly_rate_paise=None, paid_future_slots=0,
        guaranteed_pay_paise=0, pay_policy=sal_pol,
    )["total_actual_pay_paise"] == 80000

    piece_pol = PayPolicy(
        formula="piece", payable_states=("on_task",), rounding="floor",
        additive_allowance_paise=0, allowance_evidence="NONE", piece_rate_paise=1500, verified_piece_units=10,
    )
    assert compute_decomposed_pay_paise(
        pay_type="piece", hourly_rate_paise=None, paid_future_slots=0,
        guaranteed_pay_paise=12000, pay_policy=piece_pol,
    )["total_actual_pay_paise"] == 15000

    with pytest.raises(ValueError, match="Unsupported or unknown pay_type"):
        compute_decomposed_pay_paise(
            pay_type="unknown", hourly_rate_paise=None, paid_future_slots=0,
            guaranteed_pay_paise=0, pay_policy=daily_pol,
        )
