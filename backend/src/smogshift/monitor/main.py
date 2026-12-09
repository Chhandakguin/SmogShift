"""Monitoring process entry point with scheduled source checks, freshness enforcement, and durable jobs."""

from collections.abc import Callable
import os
import time
from typing import Any

from sqlalchemy.orm import Session

from smogshift.database import create_session_factory, create_sqlite_engine
from smogshift.services.monitoring import (
    assess_persisted_freshness,
    detect_material_change,
    invalidate_stale_plans,
    process_queued_monitoring_jobs,
    submit_durable_monitoring_job,
)

FORECAST_POLL_SECONDS = 30 * 60
REGULATORY_POLL_SECONDS = 15 * 60


def run_monitoring_cycle(
    session: Session,
    *,
    organization_id: str,
    run_id: str,
    forecast_id: str,
    document_id: str,
    prev_pm25_ug_m3: list[float],
    curr_pm25_ug_m3: list[float],
    prev_reg_hash: str,
    curr_reg_hash: str,
    event_id: str,
    job_id: str,
    job_handler: Callable[[Any], Any] | None = None,
) -> dict[str, Any]:
    """Execute one scheduled monitoring cycle: derive assessment strictly from persisted source-bound evidence."""
    import json
    from smogshift.database.models import ForecastSnapshot, MonitoringSource, RegulatoryDocument
    from smogshift.services.monitoring import DEFAULT_PM25_THRESHOLD_UG_M3, MaterialChangeAssessment
    source = session.get(MonitoringSource, (event_id, organization_id))
    if (source is None or source.run_id != run_id or source.forecast_id != forecast_id
            or source.document_id != document_id):
        raise ValueError("Exact persisted event source is required before assessment mutations")
    forecast = session.get(ForecastSnapshot, forecast_id)
    doc = session.get(RegulatoryDocument, document_id)
    if forecast is None or doc is None:
        raise ValueError("Persisted ForecastSnapshot and RegulatoryDocument are required")
    evidence = json.loads(source.source_json)
    freshness = assess_persisted_freshness(session, forecast_id=forecast_id, document_id=document_id)
    forecast_ok = freshness["forecast_ok"] and not bool(evidence.get("forecast_error")) and not bool(evidence.get("source_failure"))
    reg_ok = freshness["reg_ok"] and not bool(evidence.get("regulatory_error"))
    reg_changed = (
        ("document_hash" in evidence and evidence.get("document_hash") != doc.document_hash)
        or bool(evidence.get("regulatory_review_required"))
    )
    persisted_delta = evidence.get("max_pm25_delta_ug_m3")
    pm25_material = persisted_delta is not None and float(persisted_delta) >= DEFAULT_PM25_THRESHOLD_UG_M3
    reasons: list[str] = []
    if not forecast_ok:
        reasons.append("forecast_source_failure")
    if not reg_ok:
        reasons.append("regulatory_source_failure")
    if pm25_material:
        reasons.append(f"pm25_drift_{float(persisted_delta):.2f}_ug_m3")
    if reg_changed:
        reasons.append("regulatory_hash_changed")
    if bool(evidence.get("material_change")) and not reasons:
        reasons.append("persisted_source_material_change")
    assessment = MaterialChangeAssessment(
        material_change=bool(reasons),
        reasons=tuple(reasons),
        source_healthy=forecast_ok and reg_ok,
        max_pm25_delta_ug_m3=float(persisted_delta or 0.0),
    )
    if not assessment.material_change:
        processed = process_queued_monitoring_jobs(
            session, organization_id=organization_id, handler=job_handler
        )
        return {"assessment": assessment, "invalidated_plans": 0, "submission": None, "processed": processed}

    invalidated = invalidate_stale_plans(session, organization_id=organization_id, run_id=run_id)
    submission = submit_durable_monitoring_job(
        session, organization_id=organization_id, event_id=event_id, job_id=job_id
    )
    processed = process_queued_monitoring_jobs(
        session, organization_id=organization_id, handler=job_handler
    )
    return {
        "assessment": assessment,
        "invalidated_plans": invalidated,
        "submission": submission,
        "processed": processed,
    }


def default_monitoring_tick(
    session: Session,
    *,
    organization_id: str | None,
    job_handler: Callable[[Any], Any] | None = None,
) -> dict[str, Any]:
    """Execute one default monitoring tick without a no-op handler; missing handler preserves queued work."""
    if not organization_id or not organization_id.strip():
        return {"status": "idle_no_org_configured"}
    run_id = os.environ.get("SMOGSHIFT_MONITOR_RUN_ID")
    document_id = os.environ.get("SMOGSHIFT_MONITOR_DOCUMENT_ID")
    target_json = os.environ.get("SMOGSHIFT_MONITOR_TARGET_JSON")
    if job_handler is None and run_id and document_id and target_json:
        from smogshift.services.monitor_runtime import retrieve_monitoring_sources, execute_source_bound_job
        from smogshift.solver.persistence import load_bound_request
        from smogshift.solver.contracts import Target
        request = load_bound_request(session, organization_id=organization_id, run_id=run_id)
        prefix = request.execution_prefix
        if prefix is None:
            return {"status": "blocked_missing_reviewed_execution_prefix"}
        retrieval = retrieve_monitoring_sources(session, organization_id=organization_id,
            run_id=run_id, document_id=document_id, execution_evidence_id=prefix.execution_evidence_id,
            target=Target.model_validate_json(target_json))
        processed = process_queued_monitoring_jobs(session, organization_id=organization_id,
            handler=lambda job: execute_source_bound_job(session, job))
        return {"retrieval": retrieval, "processed": processed}
    return process_queued_monitoring_jobs(session, organization_id=organization_id, handler=job_handler)


def run_monitoring_loop(
    *,
    session_factory: Callable[[], Session],
    tick_fn: Callable[[Session], dict[str, Any]],
    poll_seconds: int = min(FORECAST_POLL_SECONDS, REGULATORY_POLL_SECONDS),
    max_cycles: int | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    """Run scheduled monitoring ticks (retrieval, assessment, job processing) for up to max_cycles."""
    results: list[dict[str, Any]] = []
    cycles = 0
    while max_cycles is None or cycles < max_cycles:
        with session_factory() as session:
            results.append(tick_fn(session))
        cycles += 1
        if max_cycles is not None and cycles >= max_cycles:
            break
        sleep_fn(poll_seconds)
    return results


def main(
    max_cycles: int | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    job_handler: Callable[[Any], Any] | None = None,
) -> list[dict[str, Any]]:
    """Scheduled monitoring daemon entry point (no default no-op handler)."""
    db_url = os.environ.get("SMOGSHIFT_DATABASE_URL", "sqlite:///smogshift.db")
    engine = create_sqlite_engine(db_url)
    session_factory = create_session_factory(engine)
    org_id = os.environ.get("SMOGSHIFT_MONITOR_ORG_ID")
    print(f"smogshift-monitor: polling forecast={FORECAST_POLL_SECONDS}s reg={REGULATORY_POLL_SECONDS}s", flush=True)

    return run_monitoring_loop(
        session_factory=session_factory,
        tick_fn=lambda session: default_monitoring_tick(
            session,
            organization_id=org_id,
            job_handler=job_handler,
        ),
        poll_seconds=min(FORECAST_POLL_SECONDS, REGULATORY_POLL_SECONDS),
        max_cycles=max_cycles,
        sleep_fn=sleep_fn,
    )


if __name__ == "__main__":
    main()
