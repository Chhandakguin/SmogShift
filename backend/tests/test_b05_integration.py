"""B05 Cycle 2 end-to-end integration test: 0005 schema, WageShield, TaskExecution backlog, counterfactual, durable monitor."""

from datetime import date, datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import select

from smogshift.database import create_session_factory, create_sqlite_engine
from smogshift.database.models import RegulatoryDocument, Task, TaskExecution, MonitoringSource
from smogshift.monitor.main import run_monitoring_cycle
from smogshift.services.backlog import get_backlog_summary, record_task_completion
from smogshift.services.interventions import evaluate_counterfactual_intervention
from smogshift.services.monitoring import prepare_future_only_reoptimization
from smogshift.services.wageshield import (
    compute_and_read_wageshield_projections,
    record_disruption_event_idempotent,
    transition_disruption_event,
)
from smogshift.solver.contracts import Target
from smogshift.solver.cpsat_model import solve_target
from test_b04_integration import _seed_b04_db
from test_solver_core import fixture, request as make_request


def _upgrade_fresh_db(db_file: Path) -> None:
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")
    command.upgrade(cfg, "head")


def test_b05_end_to_end_workflow(tmp_path: Path) -> None:
    """Verify B05 Cycle 2 workflow end-to-end with TaskExecution, realized ledger loss, and durable jobs."""
    data, policy = fixture()
    data["forecast_reference"] = "F1"
    data["scenario_set_version"] = "SS1"
    req = make_request(data, policy, mode="robust")
    target = Target(b_paise=0, u_slots=1, t_score=1)
    cand, _ = solve_target(req, target)
    assert cand is not None

    db_file = tmp_path / "b05_int.db"
    _upgrade_fresh_db(db_file)
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    SessionLocal = create_session_factory(engine)
    now = datetime.now(timezone.utc)

    with SessionLocal() as session:
        sc_map = _seed_b04_db(session, data, now)
        org = data["organization_id"]
        session.add(
            RegulatoryDocument(
                document_id="DOC1", authority="CAQM", document_title="Order",
                document_number="1", issued_at="2026-12-08", effective_from="2026-12-08",
                jurisdiction_id="DELHI_NCR", official_url="https://caqm.nic.in/o.pdf",
                document_hash="h_reg", retrieved_at=now, verification_status="verified",
            )
        )
        session.commit()

        ws_res = compute_and_read_wageshield_projections(
            session,
            organization_id=org,
            run_id="RUN_B05",
            forecast_snapshot_id="F1",
            scenario_set_id="SS1",
            scenario_ids_by_name=sc_map,
            request=req,
            target=target,
            candidate_or_validated=cand,
        )

        record_disruption_event_idempotent(
            session,
            organization_id=org,
            event_id="E_INT_1",
            worker_id=data["workers"][0]["worker_id"],
            task_id=data["tasks"][0]["task_id"],
            original_assignment_id="ASG_INT_1",
            disruption_start="08:00",
            disruption_end="09:00",
            reason_code="PM25_DRIFT",
            actual_lost_work_minutes=60,
            estimated_income_gap_paise=5000,
        )
        transition_disruption_event(
            session, organization_id=org, event_id="E_INT_1", target_status="confirmed", evidence_reference="DOC1"
        )
        resolved = transition_disruption_event(
            session,
            organization_id=org,
            event_id="E_INT_1",
            target_status="resolved",
            evidence_reference=ws_res["plan_id"],
            realized_income_gap_paise=3500,
        )
        assert resolved.realized_income_gap_paise == 3500

        horizon = date(2026, 12, 8)
        for task_row in session.scalars(select(Task).where(Task.organization_id == org)).all():
            task_row.scheduled_date = "2026-12-08"
            task_row.original_demand_minutes = task_row.duration_minutes
        session.commit()

        tid = data["tasks"][0]["task_id"]
        wid = data["workers"][0]["worker_id"]
        session.add(
            TaskExecution(
                execution_id="EX_INT_1", organization_id=org, task_id=tid, worker_id=wid,
                executed_date="2026-12-08", executed_minutes=30, verification_status="verified",
            )
        )
        session.commit()
        record_task_completion(
            session, organization_id=org, task_id=tid, execution_id="EX_INT_1", horizon_start_date=horizon
        )
        assert get_backlog_summary(session, organization_id=org, horizon_start_date=horizon)["completed_minutes"] > 0

        # This simulation assessment is source-bound but has no reviewed execution prefix.
        # Actual retrieval and validated replacement persistence are covered by test_b05_imp022.
        session.add(MonitoringSource(event_id="MON_1",organization_id=org,run_id="RUN_B05",
            forecast_id="F1",document_id="DOC1",request_json=req.model_dump_json(),
            target_json=target.model_dump_json(),
            source_json='{"simulation_assessment":true,"max_pm25_delta_ug_m3":30.0,"material_change":true}'))
        session.commit()
        cycle = run_monitoring_cycle(
            session,
            organization_id=org,
            run_id="RUN_B05",
            forecast_id="F1",
            document_id="DOC1",
            prev_pm25_ug_m3=[100.0, 120.0],
            curr_pm25_ug_m3=[130.0, 120.0],
            prev_reg_hash="h1",
            curr_reg_hash="h1",
            event_id="MON_1",
            job_id="JOB_1",
        )
        assert cycle["invalidated_plans"] == 1
        assert cycle["processed"]["completed"] == []
        assert cycle["processed"]["status"] == "handler_not_configured"

        import pytest
        with pytest.raises(ValueError, match="Authoritative reviewed"):
            evaluate_counterfactual_intervention(
                req, target, kind="verified_paid_suspension", suspension_evidence_id="DOC1",
                worker_entitlements={wid: 500}, session=session,
            )
        cf = evaluate_counterfactual_intervention(
            req, target, kind="verified_paid_suspension",
            worker_entitlements={wid: 500},
            evidence_mode="hypothetical_simulation",
            simulation_assumption="What-if worker-specific paid suspension allowance",
        )
        assert cf.recommendation is None
        assert cf.is_hypothetical is True
        assert cf.verified_evidence_refs == ()

    # The prior test supplied a planned full-day schedule as actual history. That path must reject.
    import pytest
    from test_b05_mathematics import bind
    from smogshift.solver.contracts import Slot
    with pytest.raises(ValueError,match="mandatory"):
        prepare_future_only_reoptimization(req,target,current_slot=1,actual_slots=cand.slots,completed_task_ids={tid})
    bound=bind(data,policy,partial=True)
    prefix=bound.execution_prefix
    actual=tuple(Slot(worker_id=w.worker_id,slot=r.slot,state=r.state,zone_id=r.zone_id,task_id=r.task_id,roles=r.roles)
                 for w in prefix.workers for r in w.slots)
    reopt=prepare_future_only_reoptimization(req,target,current_slot=1,actual_slots=actual,
        completed_task_ids={tid},execution_prefix=prefix)
    assert reopt["approval_status"]=="pending_human_review"
    assert reopt["replacement_validated"] is not None
