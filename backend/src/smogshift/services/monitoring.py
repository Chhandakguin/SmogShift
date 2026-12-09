"""B05 Wave 3 monitoring loop, freshness enforcement, org-scoped coalescing, and stale-plan invalidation."""

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from uuid import uuid4
from typing import Any

from sqlalchemy import select, update, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from smogshift.database.models import (
    MonitoringSource,
    SolverRunBinding,
    CandidatePlan,
    ForecastSnapshot,
    RegulatoryDocument,
)
from smogshift.services.forecasts import is_forecast_fresh
from smogshift.services.regulatory import is_regulatory_check_fresh
from smogshift.solver.contracts import (
    ExecutionPrefixContract,
    Slot,
    SolveRequest,
    Target,
)
from smogshift.solver.cpsat_model import solve_target
from smogshift.solver.validator import ValidatedCandidate, validate_candidate, validate_execution_prefix

DEFAULT_PM25_THRESHOLD_UG_M3 = 25.0


@dataclass(frozen=True)
class MaterialChangeAssessment:
    material_change: bool
    reasons: tuple[str, ...]
    source_healthy: bool
    max_pm25_delta_ug_m3: float


def detect_material_change(
    *,
    prev_pm25_ug_m3: list[float],
    curr_pm25_ug_m3: list[float],
    prev_reg_hash: str,
    curr_reg_hash: str,
    eligibility_changed: bool = False,
    forecast_ok: bool = True,
    reg_ok: bool = True,
    threshold_ug_m3: float = DEFAULT_PM25_THRESHOLD_UG_M3,
) -> MaterialChangeAssessment:
    """Detect material forecast drift (>= 25 ug/m3), regulatory changes, or source failures."""
    reasons: list[str] = []
    if not forecast_ok:
        reasons.append("forecast_source_failure")
    if not reg_ok:
        reasons.append("regulatory_source_failure")

    if len(prev_pm25_ug_m3) != len(curr_pm25_ug_m3):
        raise ValueError("Forecast horizon length mismatch for material-change comparison.")

    max_delta = max((abs(a - b) for a, b in zip(prev_pm25_ug_m3, curr_pm25_ug_m3)), default=0.0)
    if max_delta >= threshold_ug_m3:
        reasons.append(f"pm25_drift_{max_delta:.2f}_ug_m3")
    if prev_reg_hash != curr_reg_hash:
        reasons.append("regulatory_hash_changed")
    if eligibility_changed:
        reasons.append("mandatory_eligibility_changed")

    return MaterialChangeAssessment(
        material_change=bool(reasons),
        reasons=tuple(reasons),
        source_healthy=forecast_ok and reg_ok,
        max_pm25_delta_ug_m3=max_delta,
    )


def assess_persisted_freshness(
    session: Session,
    *,
    forecast_id: str,
    document_id: str,
    now: datetime | None = None,
) -> dict[str, bool]:
    """Enforce persisted forecast & regulatory freshness before monitoring assessment."""
    ref = now or datetime.now(timezone.utc)
    fs = session.scalars(select(ForecastSnapshot).where(ForecastSnapshot.forecast_id == forecast_id)).one_or_none()
    doc = session.scalars(select(RegulatoryDocument).where(RegulatoryDocument.document_id == document_id)).one_or_none()
    return {
        "forecast_ok": fs is not None and is_forecast_fresh(fs.fetched_at, now=ref),
        "reg_ok": doc is not None and doc.verification_status == "verified" and is_regulatory_check_fresh(doc.retrieved_at, now=ref),
    }


def invalidate_stale_plans(session: Session, *, organization_id: str, run_id: str) -> int:
    """Mark active plans for an invalidated run as stale so they cannot be served as current."""
    plans = session.scalars(
        select(CandidatePlan).where(
            CandidatePlan.organization_id == organization_id,
            CandidatePlan.run_id == run_id,
        )
    ).all()
    count = 0
    for p in plans:
        p.pareto_status = "stale_invalidated"
        count += 1
    session.commit()
    return count


class MonitoringCoordinator:
    """Organization-scoped duplicate-event protection, job coalescing, and newer pending event preservation."""

    def __init__(self) -> None:
        self._seen_events: set[tuple[str, str]] = set()
        self._active_job_by_org: dict[str, str] = {}
        self._queued_events_by_org: dict[str, list[str]] = {}

    def submit_event(self, *, organization_id: str, event_id: str, job_id: str) -> dict[str, Any]:
        """Deduplicate per-organization (organization_id, event_id) and preserve newer pending events."""
        key = (organization_id, event_id)
        if key in self._seen_events:
            return {"accepted": False, "reason": "duplicate_event", "job_id": self._active_job_by_org.get(organization_id)}
        self._seen_events.add(key)

        if organization_id in self._active_job_by_org:
            self._queued_events_by_org.setdefault(organization_id, []).append(event_id)
            return {
                "accepted": True,
                "coalesced": True,
                "job_id": self._active_job_by_org[organization_id],
                "queued_follow_up": len(self._queued_events_by_org[organization_id]),
            }

        self._active_job_by_org[organization_id] = job_id
        return {"accepted": True, "coalesced": False, "job_id": job_id}

    def complete_job(self, *, organization_id: str) -> list[str]:
        """Complete active job and return preserved newer pending events for follow-up reoptimization."""
        self._active_job_by_org.pop(organization_id, None)
        return self._queued_events_by_org.pop(organization_id, [])


def reconstruct_execution_prefix(
    session: Session,
    request: SolveRequest,
    *,
    organization_id: str,
    current_slot: int,
    execution_evidence_id: str,
    travel_end_zones: dict[tuple[str, int], str] | None = None,
    rest_reset_slots: dict[str, tuple[int, ...]] | None = None,
    applied_guarantees_paise: dict[str, int] | None = None,
    applied_allowances_paise: dict[str, int] | None = None,
    slot_roles: dict[tuple[str, int], tuple[str, ...]] | None = None,
) -> ExecutionPrefixContract:
    """Consume immutable reviewed decomposition; historical facts are never inferred."""
    from .execution_evidence import load_execution_review
    if any(value is not None for value in (travel_end_zones, rest_reset_slots,
            applied_guarantees_paise, applied_allowances_paise, slot_roles)):
        raise ValueError("Caller overrides cannot replace reviewed execution evidence")
    return load_execution_review(session, request, organization_id=organization_id,
        evidence_id=execution_evidence_id, current_slot=current_slot)


def prepare_future_only_reoptimization(
    request: SolveRequest,
    target: Target,
    *,
    current_slot: int,
    actual_slots: tuple[Slot, ...],
    completed_task_ids: set[str],
    execution_prefix: ExecutionPrefixContract | None = None,
) -> dict[str, Any]:
    """Future-only solve requires verified, request-bound actual execution; never reconstruct actuals from forecasts."""
    if execution_prefix is None:
        raise ValueError("ExecutionPrefixContract is mandatory for future-only reoptimization")
    validate_execution_prefix(request,execution_prefix)
    if current_slot != execution_prefix.current_slot:
        raise ValueError("Execution prefix cutoff mismatch")
    bound = request.with_execution_prefix(execution_prefix)
    supplied = {(r.worker_id,r.slot):r for r in actual_slots}
    if len(supplied)!=len(actual_slots):
        raise ValueError("Duplicate actual slot")
    expected = {(w.worker_id,r.slot):r for w in execution_prefix.workers for r in w.slots}
    if set(supplied)!=set(expected) or any((supplied[k].state,supplied[k].zone_id,supplied[k].task_id,supplied[k].roles)
        != (r.state,r.zone_id,r.task_id,r.roles) for k,r in expected.items()):
        raise ValueError("Actual slots differ from immutable prefix")
    completed = {tid for tid,value in execution_prefix.remaining_demand_slots.items() if value==0}
    if completed_task_ids != completed:
        raise ValueError("Completed tasks differ from conserved prefix demand")
    candidate,_ = solve_target(bound,target)
    report = validate_candidate(bound,candidate,expected_target=target) if candidate is not None else None
    return dict(replacement_validated=report.validated if report and report.is_valid else None,
        approval_status="pending_human_review",request=bound,
        realized_exposure_scaled={w.worker_id:sum(r.realized_exposure_scaled for r in w.slots) for w in execution_prefix.workers},
        realized_productive_pay_paise={w.worker_id:w.realized_productive_pay_paise for w in execution_prefix.workers},
        worker_locations={w.worker_id:w.boundary_zone_id for w in execution_prefix.workers},
        remaining_tasks=tuple(tid for tid,value in execution_prefix.remaining_demand_slots.items() if value>0))



import hashlib as _hashlib
import json as _json
from smogshift.database.models import MonitoringJob


def _parse_follow_up_events(raw_json: str) -> list[str]:
    """Parse persisted follow-up event IDs in FIFO order without duplicates."""
    parsed = _json.loads(raw_json or "[]")
    if not isinstance(parsed, list):
        raise ValueError("MonitoringJob.queued_follow_up_json must be a JSON list.")
    seen: set[str] = set()
    ordered: list[str] = []
    for item in parsed:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"Invalid follow-up event_id {item!r} in queued_follow_up_json.")
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def _derive_follow_up_job_id(session: Session, *, organization_id: str, event_id: str) -> str:
    """Derive a deterministic, org-isolated, globally unique MonitoringJob.job_id (<= 64 chars)."""
    digest = _hashlib.sha256(_json.dumps([organization_id, event_id]).encode("utf-8")).hexdigest()[:24]
    candidate = f"followup_{digest}"
    if session.get(MonitoringJob, candidate) is None:
        return candidate
    suffix = 1
    while True:
        alt = f"followup_{digest}_{suffix}"
        if session.get(MonitoringJob, alt) is None:
            return alt
        suffix += 1


def _find_existing_event_job(session: Session, *, organization_id: str, event_id: str) -> MonitoringJob | None:
    """Find an existing org-scoped job whose primary event_id or pending follow-ups already include event_id."""
    direct = session.scalars(
        select(MonitoringJob).execution_options(populate_existing=True).where(
            MonitoringJob.organization_id == organization_id,
            MonitoringJob.event_id == event_id,
        )
    ).one_or_none()
    if direct is not None:
        return direct
    org_jobs = session.scalars(
        select(MonitoringJob).execution_options(populate_existing=True)
        .where(
            MonitoringJob.organization_id == organization_id,
            MonitoringJob.queued_follow_up_json != "[]",
        )
        .order_by(MonitoringJob.created_at.asc())
    ).all()
    for job in org_jobs:
        if event_id in _parse_follow_up_events(job.queued_follow_up_json):
            return job
    return None


def _promote_follow_up_events(
    session: Session,
    *,
    organization_id: str,
    follow_up_events: list[str],
    exclude_job_id: str,
    now: datetime,
) -> MonitoringJob | None:
    """Atomically stage durable follow-up MonitoringJob creation in the active transaction (caller commits)."""
    if not follow_up_events:
        return None
    session.flush()  # Make staged terminal transitions/promotions visible with autoflush=False.

    other_active = session.scalars(
        select(MonitoringJob).execution_options(populate_existing=True)
        .where(
            MonitoringJob.organization_id == organization_id,
            MonitoringJob.status.in_(["queued", "running"]),
            MonitoringJob.job_id != exclude_job_id,
        )
        .order_by(MonitoringJob.created_at.asc())
    ).first()

    existing_other_follow_ups: set[str] = set()
    if other_active is not None:
        existing_other_follow_ups.update(_parse_follow_up_events(other_active.queued_follow_up_json))

    unseen: list[str] = []
    seen_local: set[str] = set()
    for ev in follow_up_events:
        if ev in seen_local or ev in existing_other_follow_ups:
            continue
        seen_local.add(ev)
        direct = session.scalars(
            select(MonitoringJob).execution_options(populate_existing=True).where(
                MonitoringJob.organization_id == organization_id,
                MonitoringJob.event_id == ev,
            )
        ).one_or_none()
        if direct is None:
            unseen.append(ev)

    if not unseen:
        return None

    if other_active is not None:
        merged = _parse_follow_up_events(other_active.queued_follow_up_json)
        merged.extend(unseen)
        other_active.queued_follow_up_json = _json.dumps(merged)
        other_active.updated_at = now
        return other_active

    next_event_id = unseen[0]
    remaining = unseen[1:]
    new_job_id = _derive_follow_up_job_id(session, organization_id=organization_id, event_id=next_event_id)
    follow_up_job = MonitoringJob(
        job_id=new_job_id,
        organization_id=organization_id,
        event_id=next_event_id,
        source_event_id=next_event_id,
        status="queued",
        queued_follow_up_json=_json.dumps(remaining),
        attempt_count=0,
        created_at=now,
        updated_at=now,
    )
    session.add(follow_up_job)
    return follow_up_job


def submit_durable_monitoring_job(
    session: Session,
    *,
    organization_id: str,
    event_id: str,
    job_id: str,
) -> dict[str, Any]:
    """Durable DB-backed org-scoped deduplication, coalescing, and follow-up event preservation."""
    _queue_lock(session)
    if session.get(MonitoringSource, (event_id, organization_id)) is None:
        raise ValueError("Immutable organization-scoped event source is required")
    dup = _find_existing_event_job(session, organization_id=organization_id, event_id=event_id)
    if dup is not None:
        return {"accepted": False, "reason": "duplicate_event", "job_id": dup.job_id}

    active = session.scalars(
        select(MonitoringJob).execution_options(populate_existing=True)
        .where(
            MonitoringJob.organization_id == organization_id,
            MonitoringJob.status.in_(["queued", "running"]),
            MonitoringJob.source_event_id == MonitoringJob.event_id,
        )
        .order_by(MonitoringJob.created_at.asc())
    ).first()
    now = datetime.now(timezone.utc)
    if active is not None:
        follow_ups = _parse_follow_up_events(active.queued_follow_up_json)
        follow_ups.append(event_id)
        active.queued_follow_up_json = _json.dumps(follow_ups)
        active.updated_at = now
        session.commit()
        return {"accepted": True, "coalesced": True, "job_id": active.job_id, "queued_follow_up": len(follow_ups)}

    job = MonitoringJob(
        job_id=job_id,
        organization_id=organization_id,
        event_id=event_id,
        source_event_id=event_id,
        status="queued",
        queued_follow_up_json="[]",
        attempt_count=0,
        created_at=now,
        updated_at=now,
    )
    session.add(job)
    session.commit()
    return {"accepted": True, "coalesced": False, "job_id": job_id}


def _queue_lock(session):
    # SQLite's writer lock serializes read/modify/write FIFO operations across processes.
    session.execute(text("UPDATE monitoring_jobs SET job_id=job_id WHERE 0"))


def _owned_job(session, organization_id, job_id):
    token = session.info.get("monitor_leases", {}).get(job_id)
    now = datetime.now(timezone.utc)
    with session.no_autoflush:
        matched = session.execute(update(MonitoringJob).where(
            MonitoringJob.organization_id == organization_id,
            MonitoringJob.job_id == job_id, MonitoringJob.status == "running",
            MonitoringJob.lease_token == token, MonitoringJob.lease_token.is_not(None),
            MonitoringJob.lease_expires_at > now,
        ).values(updated_at=now).execution_options(synchronize_session=False)).rowcount
    if matched != 1:
        session.rollback()
        raise ValueError("Running job requires an owned, unexpired fenced lease")
    session.flush()  # Flush staged result only AFTER the ownership CAS succeeds.
    return session.scalars(select(MonitoringJob).execution_options(populate_existing=True).where(
        MonitoringJob.organization_id == organization_id, MonitoringJob.job_id == job_id,
    ).execution_options(populate_existing=True)).one()


def start_durable_monitoring_job(session: Session, *, organization_id: str, job_id: str,
                                  lease_seconds: int = 120) -> MonitoringJob:
    """Atomic compare-and-swap claim; the partial unique index fences concurrent org runs."""
    if type(lease_seconds) is not int or not 30 <= lease_seconds <= 300:
        raise ValueError("Lease must be 30..300 seconds")
    now = datetime.now(timezone.utc)
    token = uuid4().hex
    try:
        count = session.execute(update(MonitoringJob).where(
            MonitoringJob.organization_id == organization_id, MonitoringJob.job_id == job_id,
            MonitoringJob.status.in_(["queued", "failed"]),
            MonitoringJob.source_event_id == MonitoringJob.event_id,
        ).values(status="running", lease_token=token,
            lease_expires_at=now + timedelta(seconds=lease_seconds), started_at=now,
            updated_at=now, attempt_count=MonitoringJob.attempt_count + 1)
            .execution_options(synchronize_session=False)).rowcount
        if count != 1:
            raise ValueError("Job is not claimable or lacks immutable source binding")
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.info.setdefault("monitor_leases", {})[job_id] = token
    return session.scalars(select(MonitoringJob).execution_options(populate_existing=True).where(MonitoringJob.job_id == job_id)
                           .execution_options(populate_existing=True)).one()


def fail_durable_monitoring_job(
    session: Session, *, organization_id: str, job_id: str, error_message: str, requeue: bool = False
) -> MonitoringJob:
    """Record failure on a MonitoringJob; requeue preserves follow-ups, terminal failure promotes them durably."""
    job = _owned_job(session, organization_id, job_id)
    now = datetime.now(timezone.utc)
    try:
        job.last_error = error_message
        job.status = "queued" if requeue else "failed"
        job.updated_at = now
        job.lease_token = None
        job.lease_expires_at = None
        if not requeue:
            follow_ups = _parse_follow_up_events(job.queued_follow_up_json)
            job.queued_follow_up_json = "[]"
            _promote_follow_up_events(
                session,
                organization_id=organization_id,
                follow_up_events=follow_ups,
                exclude_job_id=job.job_id,
                now=now,
            )
        session.commit()
    except Exception:
        session.rollback()
        raise
    session.refresh(job)
    return job


def recover_interrupted_monitoring_jobs(session: Session, *, organization_id: str) -> list[str]:
    """Re-queue interrupted 'running' jobs and promote any orphaned follow-ups on terminal jobs."""
    _queue_lock(session)
    stuck = session.scalars(
        select(MonitoringJob).execution_options(populate_existing=True)
        .where(
            MonitoringJob.organization_id == organization_id,
            MonitoringJob.status == "running",
            MonitoringJob.lease_token.is_not(None),
            MonitoringJob.lease_expires_at <= datetime.now(timezone.utc),
        )
        .order_by(MonitoringJob.created_at.asc())
    ).all()
    orphaned_terminal = session.scalars(
        select(MonitoringJob).execution_options(populate_existing=True)
        .where(
            MonitoringJob.organization_id == organization_id,
            MonitoringJob.status.in_(["completed", "failed"]),
            MonitoringJob.queued_follow_up_json != "[]",
        )
        .order_by(MonitoringJob.created_at.asc())
    ).all()
    legacy_unbound = session.scalars(
        select(MonitoringJob).execution_options(populate_existing=True)
        .where(
            MonitoringJob.organization_id == organization_id,
            MonitoringJob.status.in_(["queued", "running"]),
            MonitoringJob.source_event_id.is_(None),
        )
        .order_by(MonitoringJob.created_at.asc())
    ).all()
    now = datetime.now(timezone.utc)
    recovered: list[str] = []
    try:
        for job in stuck:
            job.status = "queued"
            job.lease_token = None
            job.lease_expires_at = None
            job.last_error = "recovered_after_interruption"
            job.updated_at = now
            recovered.append(job.job_id)
        for job in legacy_unbound:
            follow_ups = _parse_follow_up_events(job.queued_follow_up_json)
            job.queued_follow_up_json = "[]"
            job.status = "failed"
            job.last_error = "legacy_unbound_isolated"
            job.lease_token = None
            job.lease_expires_at = None
            job.updated_at = now
            _promote_follow_up_events(
                session,
                organization_id=organization_id,
                follow_up_events=follow_ups,
                exclude_job_id=job.job_id,
                now=now,
            )
        for job in orphaned_terminal:
            follow_ups = _parse_follow_up_events(job.queued_follow_up_json)
            job.queued_follow_up_json = "[]"
            job.updated_at = now
            _promote_follow_up_events(
                session,
                organization_id=organization_id,
                follow_up_events=follow_ups,
                exclude_job_id=job.job_id,
                now=now,
            )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return recovered


EXPLICIT_SUCCESS_STATUSES: frozenset[str] = frozenset({"completed", "succeeded", "ok"})
EXPLICIT_FAILURE_STATUSES: frozenset[str] = frozenset({"failed", "error", "unhandled", "skipped", "rejected"})


def _validate_handler_success(result: Any) -> str | None:
    """Require an explicit successful handler result; return failure reason for None, empty, contradictory, or malformed responses."""
    if result is True:
        return None
    if result is False:
        return "Monitoring job handler returned False."
    if result is None:
        return "Monitoring job handler returned None; explicit success result is required."
    if isinstance(result, dict):
        if not result:
            return "Monitoring job handler returned empty dict; explicit success result is required."
        if "ok" in result and not isinstance(result["ok"], bool):
            return f"Monitoring job handler returned malformed 'ok' type {type(result['ok']).__name__!r}."
        if "success" in result and not isinstance(result["success"], bool):
            return f"Monitoring job handler returned malformed 'success' type {type(result['success']).__name__!r}."
        if result.get("ok") is False or result.get("success") is False:
            return str(result.get("error") or result.get("reason") or "Monitoring job handler reported failure.")
        if "status" in result:
            status = result["status"]
            if not isinstance(status, str):
                return f"Monitoring job handler returned malformed 'status' type {type(status).__name__!r}."
            if status in EXPLICIT_FAILURE_STATUSES:
                return str(
                    result.get("error")
                    or result.get("reason")
                    or f"Monitoring job handler returned non-completed status {status!r}."
                )
            if (result.get("ok") is True or result.get("success") is True) and status not in EXPLICIT_SUCCESS_STATUSES:
                return f"Monitoring job handler returned contradictory success flag with non-success status {status!r}."
            if status in EXPLICIT_SUCCESS_STATUSES:
                return None
            return f"Monitoring job handler returned unrecognized status {status!r}; explicit success result is required."
        if result.get("ok") is True or result.get("success") is True:
            return None
        return f"Monitoring job handler returned unrecognized result dict {result!r}; explicit success result is required."
    return f"Monitoring job handler returned unrecognized result {result!r}; explicit success result is required."


def complete_durable_monitoring_job(session: Session, *, organization_id: str, job_id: str) -> list[str]:
    """Complete a running durable job, atomically submit durable follow-up job if pending, and return follow-up event_ids."""
    # Direct completion uses the same evidence boundary as the worker loop.
    job = _owned_job(session, organization_id, job_id)
    source = session.get(MonitoringSource, (job.source_event_id, organization_id))
    binding = session.get(SolverRunBinding, job.result_run_id) if job.result_run_id else None
    if (source is None or binding is None or binding.organization_id != organization_id
            or job.result_run_id != _hashlib.sha256(f"{job.job_id}/{job.lease_token}".encode()).hexdigest()
            or binding.request_hash != SolveRequest.model_validate_json(source.request_json).fingerprint):
        session.rollback()
        raise ValueError("Completion requires an exact source-bound persisted validated run")
    plan = session.scalars(select(CandidatePlan).where(CandidatePlan.run_id == binding.run_id,
        CandidatePlan.organization_id == organization_id, CandidatePlan.validation_status == "validated_simulation")).first()
    if plan is None:
        session.rollback()
        raise ValueError("Completion requires a persisted independently valid candidate")
    expected_target = Target.model_validate_json(source.target_json)
    if (plan.target_b_paise, plan.target_u_slots, plan.target_t_score) != (expected_target.b_paise, expected_target.u_slots, expected_target.t_score):
        session.rollback()
        raise ValueError("Persisted result target differs from immutable event target")
    now = datetime.now(timezone.utc)
    try:
        follow_ups = _parse_follow_up_events(job.queued_follow_up_json)
        job.status = "completed"
        job.completed_at = now
        job.updated_at = now
        job.lease_token = None
        job.lease_expires_at = None
        job.queued_follow_up_json = "[]"
        _promote_follow_up_events(
            session,
            organization_id=organization_id,
            follow_up_events=follow_ups,
            exclude_job_id=job.job_id,
            now=now,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return follow_ups


def process_queued_monitoring_jobs(
    session: Session,
    *,
    organization_id: str,
    handler: Any = None,
) -> dict[str, Any]:
    """Recover interrupted jobs and execute queued MonitoringJobs via handler(job).

    Missing handler preserves queued jobs untouched (never marks completed). Non-callable handlers reject.
    Handler must persist the exact source-bound validated result for this lease. Success flags alone
    reject. Failures roll back partial writes and preserve durable follow-up ordering.
    """
    if handler is not None and not callable(handler):
        raise TypeError("Monitoring job handler must be callable or None.")

    recovered = recover_interrupted_monitoring_jobs(session, organization_id=organization_id)
    queued = session.scalars(
        select(MonitoringJob).execution_options(populate_existing=True)
        .where(
            MonitoringJob.organization_id == organization_id,
            MonitoringJob.status == "queued",
            MonitoringJob.source_event_id == MonitoringJob.event_id,
        )
        .order_by(MonitoringJob.created_at.asc())
    ).all()
    if handler is None:
        return {
            "status": "handler_not_configured",
            "recovered": recovered,
            "queued": [job.job_id for job in queued],
            "completed": [],
            "failed": [],
            "errors": {},
            "follow_up_events": [],
            "follow_up_jobs": [],
        }

    initial_queued_ids = [job.job_id for job in queued]
    completed_ids: list[str] = []
    failed_ids: list[str] = []
    errors: dict[str, str] = {}
    follow_ups: list[str] = []
    for job_id in initial_queued_ids:
        try:
            started_job = start_durable_monitoring_job(session, organization_id=organization_id, job_id=job_id)
        except (ValueError, IntegrityError):
            session.rollback()
            continue
        try:
            result = handler(started_job)
            failure_reason = _validate_handler_success(result)
            if failure_reason is None:
                result_run_id = result.get("run_id") if isinstance(result, dict) else None
                binding = session.get(SolverRunBinding, result_run_id) if result_run_id else None
                source = session.get(MonitoringSource, (started_job.source_event_id, organization_id))
                if (binding is None or binding.organization_id != organization_id or source is None
                        or result_run_id != _hashlib.sha256(f"{started_job.job_id}/{started_job.lease_token}".encode()).hexdigest()
                        or binding.request_hash != SolveRequest.model_validate_json(source.request_json).fingerprint):
                    failure_reason = "Handler did not persist the exact source-bound validated request"
                else:
                    started_job.result_run_id = result_run_id
        except Exception as exc:
            session.rollback()
            err_msg = str(exc) or exc.__class__.__name__
            persisted = session.scalars(
                select(MonitoringJob).execution_options(populate_existing=True).where(
                    MonitoringJob.organization_id == organization_id,
                    MonitoringJob.job_id == job_id,
                )
            ).one_or_none()
            if persisted is not None:
                follow_ups.extend(_parse_follow_up_events(persisted.queued_follow_up_json))
            fail_durable_monitoring_job(
                session, organization_id=organization_id, job_id=job_id, error_message=err_msg
            )
            failed_ids.append(job_id)
            errors[job_id] = err_msg
            continue

        if failure_reason is not None:
            session.rollback()
            persisted = session.scalars(
                select(MonitoringJob).execution_options(populate_existing=True).where(
                    MonitoringJob.organization_id == organization_id,
                    MonitoringJob.job_id == job_id,
                )
            ).one_or_none()
            if persisted is not None:
                follow_ups.extend(_parse_follow_up_events(persisted.queued_follow_up_json))
            fail_durable_monitoring_job(
                session, organization_id=organization_id, job_id=job_id, error_message=failure_reason
            )
            failed_ids.append(job_id)
            errors[job_id] = failure_reason
            continue

        follow_ups.extend(
            complete_durable_monitoring_job(session, organization_id=organization_id, job_id=job_id)
        )
        completed_ids.append(job_id)

    remaining_queued = [
        job.job_id
        for job in session.scalars(
            select(MonitoringJob).execution_options(populate_existing=True)
            .where(MonitoringJob.organization_id == organization_id, MonitoringJob.status == "queued")
            .order_by(MonitoringJob.created_at.asc())
        ).all()
    ]
    initial_set = set(initial_queued_ids)
    follow_up_jobs = [jid for jid in remaining_queued if jid not in initial_set]

    if not initial_queued_ids:
        status = "idle"
    elif failed_ids and completed_ids:
        status = "partial_failure"
    elif failed_ids:
        status = "failed"
    else:
        status = "completed"
    return {
        "status": status,
        "recovered": recovered,
        "queued": remaining_queued,
        "completed": completed_ids,
        "failed": failed_ids,
        "errors": errors,
        "follow_up_events": follow_ups,
        "follow_up_jobs": follow_up_jobs,
    }
