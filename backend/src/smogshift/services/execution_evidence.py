"""IMP-022: explicitly reviewed history; no inference of wages or old restrictions.

Review entry is a trusted local workflow, not B06 authenticated authorization.
The caller owns the transaction. Consumption rechecks the exact persisted records.
"""
import json
from datetime import datetime, timezone

from sqlalchemy import select

from smogshift.database.models import ExecutionReview, TaskExecution, WorkerSlotExecution
from smogshift.solver.contracts import ExecutionPrefixContract, SolveRequest


def _manifest(session, request, prefix):
    inputs, _ = request.materialize()
    request.with_execution_prefix(prefix)
    workers = {w.worker_id: w for w in prefix.workers}
    later = session.scalars(select(WorkerSlotExecution).where(
        WorkerSlotExecution.organization_id == inputs.organization_id,
        WorkerSlotExecution.executed_date == prefix.executed_date,
        WorkerSlotExecution.worker_id.in_(workers),
        WorkerSlotExecution.slot_index >= prefix.current_slot,
    )).first()
    if later is not None:
        raise ValueError("Execution exists after reviewed cutoff; a new review is required")
    rows = session.scalars(select(WorkerSlotExecution).where(
        WorkerSlotExecution.organization_id == inputs.organization_id,
        WorkerSlotExecution.executed_date == prefix.executed_date,
        WorkerSlotExecution.slot_index < prefix.current_slot,
        WorkerSlotExecution.worker_id.in_(workers),
    ).execution_options(populate_existing=True)).all()
    actual = {(r.worker_id, r.slot_index): r for r in rows}
    expected = {(w.worker_id, s.slot): s for w in prefix.workers for s in w.slots}
    if actual.keys() != expected.keys():
        raise ValueError("Execution review requires complete exact persisted slot coverage")
    minutes = {}
    for key, slot in expected.items():
        row = actual[key]
        if (row.activity_state, row.location_zone_id, row.task_id, row.realized_exposure_scaled) != (
            slot.state, slot.zone_id, slot.task_id, slot.realized_exposure_scaled
        ):
            raise ValueError("Reviewed history differs from persisted execution")
        if row.earned_pay_paise < 0:
            raise ValueError("Negative realized earnings")
        if slot.task_id is not None:
            task_key = (row.worker_id, row.task_id)
            minutes[task_key] = minutes.get(task_key, 0) + 30
    for worker in workers.values():
        # H23/D106: total paid is decomposed explicitly; never relabel it productive pay.
        paid = sum(r.earned_pay_paise for r in rows if r.worker_id == worker.worker_id)
        if paid != (worker.realized_productive_pay_paise + worker.applied_guarantee_paise
                    + worker.applied_allowance_paise):
            raise ValueError("Reviewed earnings decomposition does not reconcile to actual paid earnings")
    tasks = session.scalars(select(TaskExecution).where(
        TaskExecution.organization_id == inputs.organization_id,
        TaskExecution.executed_date == prefix.executed_date,
        TaskExecution.worker_id.in_(workers),
    ).execution_options(populate_existing=True)).all()
    verified = {}
    for row in tasks:
        if row.verification_status != "verified" or row.executed_minutes <= 0:
            raise ValueError("Task execution must be explicitly verified and positive")
        key = (row.worker_id, row.task_id)
        verified[key] = verified.get(key, 0) + row.executed_minutes
    if verified != minutes:
        raise ValueError("Task execution minutes do not reconcile to reviewed slots")
    def serialize(row):
        def normalize(value):
            if isinstance(value, datetime):
                return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value).astimezone(timezone.utc).isoformat()
            return value
        return {c.name: normalize(getattr(row, c.name)) for c in row.__table__.columns}
    return json.dumps({"slots": [serialize(r) for r in sorted(rows,key=lambda r:r.slot_exec_id)],
                       "tasks": [serialize(r) for r in sorted(tasks,key=lambda r:r.execution_id)]},
                      sort_keys=True, default=str, separators=(",", ":"))


def record_execution_review(session, request: SolveRequest, prefix: ExecutionPrefixContract,
                            *, reviewer_id: str, evidence_reference: str, reviewed_at: datetime):
    if not reviewer_id.strip() or not evidence_reference.strip():
        raise ValueError("Explicit reviewer and documentary evidence are required")
    if reviewed_at.tzinfo is None or reviewed_at > datetime.now(timezone.utc):
        raise ValueError("Review time must be aware and cannot be in the future")
    if request.execution_prefix is not None:
        raise ValueError("Review must bind the base request")
    row = ExecutionReview(evidence_id=prefix.execution_evidence_id,
        organization_id=prefix.organization_id, request_json=request.model_dump_json(),
        prefix_json=prefix.model_dump_json(), records_json=_manifest(session,request,prefix),
        reviewer_id=reviewer_id, evidence_reference=evidence_reference, reviewed_at=reviewed_at)
    session.add(row)
    session.flush()
    return row


def load_execution_review(session, request: SolveRequest, *, organization_id: str,
                          evidence_id: str, current_slot: int):
    row = session.scalars(select(ExecutionReview).where(
        ExecutionReview.evidence_id == evidence_id,
        ExecutionReview.organization_id == organization_id,
    ).execution_options(populate_existing=True)).one_or_none()
    if row is None or not row.reviewer_id.strip() or not row.evidence_reference.strip():
        raise ValueError("Immutable reviewed execution evidence is required")
    original = SolveRequest.model_validate_json(row.request_json)
    prefix = ExecutionPrefixContract.model_validate_json(row.prefix_json)
    if current_slot != prefix.current_slot or request.base_fingerprint != original.base_fingerprint:
        raise ValueError("Execution evidence is not bound to this request/cutoff; review required")
    if _manifest(session,request,prefix) != row.records_json:
        raise ValueError("Execution source records changed after review")
    return prefix
