"""WageShield service reusing B04 persistence.py & OrganizationRepository (no duplicate writes)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from smogshift.database.models import (
    CandidatePlan,
    DisruptionLedger,
    ForecastSnapshot,
    RegulatoryDocument,
    Task,
    TaskExecution,
    WageProjectionRecord,
    Worker,
)
from smogshift.database.repository import OrganizationRepository
from smogshift.solver.contracts import Candidate, SolveRequest, Target
from smogshift.solver.persistence import persist_validated_candidate
from smogshift.solver.validator import ValidatedCandidate

VALID_LEDGER_TRANSITIONS: dict[str, set[str]] = {
    "projected": {"confirmed", "resolved"},
    "confirmed": {"resolved"},
    "resolved": set(),
}


def compute_and_read_wageshield_projections(
    session: Session,
    *,
    organization_id: str,
    run_id: str,
    forecast_snapshot_id: str,
    scenario_set_id: str,
    scenario_ids_by_name: dict[str, str],
    request: SolveRequest,
    target: Target,
    candidate_or_validated: Candidate | ValidatedCandidate,
) -> dict[str, Any]:
    """Persist validated candidate via B04 persistence.py (no duplicate WageProjectionRecord) and return D106 ratios."""
    request.materialize()

    plan = persist_validated_candidate(
        session,
        organization_id=organization_id,
        run_id=run_id,
        forecast_snapshot_id=forecast_snapshot_id,
        scenario_set_id=scenario_set_id,
        scenario_ids_by_name=scenario_ids_by_name,
        request=request,
        target=target,
        candidate_or_validated=candidate_or_validated,
    )
    repo = OrganizationRepository(session, organization_id)
    projections = session.scalars(
        select(WageProjectionRecord).where(
            WageProjectionRecord.organization_id == organization_id,
            WageProjectionRecord.plan_id == plan.plan_id,
        )
    ).all()
    ratios = repo.plan_pay_ratios(plan.plan_id)
    if ratios["bpr_pct"] is None and projections:
        total_base = sum(r.expected_pay_paise for r in projections)
        if total_base > 0:
            ratios = {
                "bpr_pct": 100.0 * sum(min(r.projected_retained_pay_paise, r.expected_pay_paise) for r in projections) / total_base,
                "wpr_pct": 100.0 * sum(r.projected_retained_pay_paise for r in projections) / total_base,
            }
    return {"plan_id": plan.plan_id, "projections": projections, "ratios": ratios}


def record_disruption_event_idempotent(
    session: Session,
    *,
    organization_id: str,
    event_id: str,
    worker_id: str,
    task_id: str,
    original_assignment_id: str,
    disruption_start: str,
    disruption_end: str,
    reason_code: str,
    actual_lost_work_minutes: int,
    estimated_income_gap_paise: int,
    event_status: str = "projected",
    regulatory_reference: str | None = None,
    alternative_assignment_id: str | None = None,
) -> DisruptionLedger:
    """Persist DisruptionLedger idempotently; reject conflicting duplicate payloads."""
    if event_status not in {"projected", "confirmed", "resolved"}:
        raise ValueError(f"Invalid event_status: {event_status}")
    if actual_lost_work_minutes < 0 or estimated_income_gap_paise < 0:
        raise ValueError("Lost work minutes and income gap must be non-negative.")

    worker_row = session.scalars(
        select(Worker).where(Worker.organization_id == organization_id, Worker.worker_id == worker_id)
    ).one_or_none()
    if worker_row is None:
        raise ValueError(f"Worker {worker_id!r} not found in organization {organization_id!r}.")
    task_row = session.scalars(
        select(Task).where(Task.organization_id == organization_id, Task.task_id == task_id)
    ).one_or_none()
    if task_row is None:
        raise ValueError(f"Task {task_id!r} not found in organization {organization_id!r}.")

    existing = session.scalars(
        select(DisruptionLedger).where(
            DisruptionLedger.organization_id == organization_id,
            DisruptionLedger.event_id == event_id,
        )
    ).one_or_none()
    if existing is not None:
        if (
            existing.worker_id != worker_id
            or existing.task_id != task_id
            or existing.original_assignment_id != original_assignment_id
            or existing.disruption_start != disruption_start
            or existing.disruption_end != disruption_end
            or existing.reason_code != reason_code
            or existing.actual_lost_work_minutes != actual_lost_work_minutes
            or existing.estimated_income_gap_paise != estimated_income_gap_paise
        ):
            raise ValueError(f"Conflicting duplicate disruption event payload for event_id={event_id!r}.")
        return existing

    row = DisruptionLedger(
        organization_id=organization_id,
        event_id=event_id,
        worker_id=worker_id,
        task_id=task_id,
        original_assignment_id=original_assignment_id,
        disruption_start=disruption_start,
        disruption_end=disruption_end,
        reason_code=reason_code,
        regulatory_reference=regulatory_reference,
        alternative_assignment_id=alternative_assignment_id,
        actual_lost_work_minutes=actual_lost_work_minutes,
        estimated_income_gap_paise=estimated_income_gap_paise,
        event_status=event_status,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def transition_disruption_event(
    session: Session,
    *,
    organization_id: str,
    event_id: str,
    target_status: str,
    evidence_reference: str,
    realized_income_gap_paise: int | None = None,
) -> DisruptionLedger:
    """Advance DisruptionLedger status (projected -> confirmed -> resolved) with persisted evidence & realized gap."""
    if not evidence_reference.strip():
        raise ValueError("Evidence reference is required for disruption ledger state transition.")
    if realized_income_gap_paise is not None and realized_income_gap_paise < 0:
        raise ValueError("realized_income_gap_paise cannot be negative.")
    row = session.scalars(
        select(DisruptionLedger).where(
            DisruptionLedger.organization_id == organization_id,
            DisruptionLedger.event_id == event_id,
        )
    ).one_or_none()
    if row is None:
        raise LookupError(f"DisruptionLedger event {event_id!r} not found.")
    allowed = VALID_LEDGER_TRANSITIONS.get(row.event_status, set())
    if target_status not in allowed:
        raise ValueError(f"Invalid transition {row.event_status!r} -> {target_status!r}.")
    if target_status == "confirmed":
        reg_doc = session.scalars(
            select(RegulatoryDocument).where(
                RegulatoryDocument.document_id == evidence_reference,
                RegulatoryDocument.verification_status == "verified",
            )
        ).one_or_none()
        task_exec = session.scalars(
            select(TaskExecution).where(
                TaskExecution.organization_id == organization_id,
                TaskExecution.execution_id == evidence_reference,
                TaskExecution.verification_status == "verified",
            )
        ).one_or_none()
        forecast_snap = session.scalars(
            select(ForecastSnapshot).where(ForecastSnapshot.forecast_id == evidence_reference)
        ).one_or_none()
        if reg_doc is None and task_exec is None and forecast_snap is None:
            raise ValueError(f"Unverified or missing confirmation evidence record {evidence_reference!r}.")
    elif target_status == "resolved":
        if realized_income_gap_paise is None:
            raise ValueError("realized_income_gap_paise is required when resolving a disruption event.")
        plan_rec = session.scalars(
            select(CandidatePlan).where(
                CandidatePlan.organization_id == organization_id,
                CandidatePlan.plan_id == evidence_reference,
            )
        ).one_or_none()
        task_exec = session.scalars(
            select(TaskExecution).where(
                TaskExecution.organization_id == organization_id,
                TaskExecution.execution_id == evidence_reference,
                TaskExecution.verification_status == "verified",
            )
        ).one_or_none()
        if plan_rec is None and task_exec is None:
            raise ValueError(f"Unverified or missing resolution evidence record {evidence_reference!r}.")
    row.event_status = target_status
    if target_status == "confirmed":
        row.confirmed_evidence_ref = evidence_reference
    elif target_status == "resolved":
        row.resolved_evidence_ref = evidence_reference
        row.realized_income_gap_paise = realized_income_gap_paise
    session.commit()
    session.refresh(row)
    return row
