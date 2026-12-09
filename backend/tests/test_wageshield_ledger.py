"""B05 Wave 1 Cycle 2 tests: 0005 ledger transition evidence, realized loss, TaskExecution-backed backlog."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select

from smogshift.database import Base, create_session_factory, create_sqlite_engine
from smogshift.database.models import (
    Organization,
    RegulatoryDocument,
    Task,
    TaskExecution,
    WageProjectionRecord,
    Worker,
    WorkerSlotExecution,
    Worksite,
)
from smogshift.database.repository import OrganizationRepository
from smogshift.services.backlog import (
    apply_proposed_schedule_to_backlog,
    filter_ready_seven_day_backlog,
    get_backlog_summary,
    record_task_completion,
)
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


def test_migration_0005_parity_and_ledger_realized_loss(tmp_path: Path) -> None:
    """Verify migration 0005 ORM parity, no duplicate projections, and projected vs realized ledger evidence."""
    data, policy = fixture()
    data["forecast_reference"] = "F1"
    data["scenario_set_version"] = "SS1"
    req = make_request(data, policy, mode="robust")
    target = Target(b_paise=0, u_slots=1, t_score=1)
    candidate, _ = solve_target(req, target)
    assert candidate is not None

    db_file = tmp_path / "b05_ws.db"
    _upgrade_fresh_db(db_file)
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    assert set(Base.metadata.tables.keys()).issubset(set(inspect(engine).get_table_names()))
    SessionLocal = create_session_factory(engine)
    now = datetime.now(timezone.utc)

    with SessionLocal() as session:
        sc_map = _seed_b04_db(session, data, now)
        OrganizationRepository(session, data["organization_id"]).save_input("SNAP_WS", data)
        ws_res = compute_and_read_wageshield_projections(
            session,
            organization_id=data["organization_id"],
            run_id="RUN_WS",
            forecast_snapshot_id="F1",
            scenario_set_id="SS1",
            scenario_ids_by_name=sc_map,
            request=req,
            target=target,
            candidate_or_validated=candidate,
        )
        assert len(session.scalars(select(WageProjectionRecord)).all()) == len(data["workers"])
        assert ws_res["ratios"]["bpr_pct"] <= 100.0

        e1 = record_disruption_event_idempotent(
            session,
            organization_id=data["organization_id"],
            event_id="EVT_1",
            worker_id=data["workers"][0]["worker_id"],
            task_id=data["tasks"][0]["task_id"],
            original_assignment_id="ASG_1",
            disruption_start="08:00",
            disruption_end="09:00",
            reason_code="CAQM_BAN",
            actual_lost_work_minutes=60,
            estimated_income_gap_paise=10000,
        )
        assert e1.realized_income_gap_paise is None

        # Cross-organization worker_id write must be rejected
        session.add(Organization(organization_id="ORG_OTHER", organization_name="Other Org", industry_id=data["industry_id"]))
        session.commit()
        session.add(
            Worksite(
                site_id="SITE_OTHER", organization_id="ORG_OTHER", site_name="Other Site",
                latitude=28.6, longitude=77.2, jurisdiction_id="DELHI_NCR",
            )
        )
        session.commit()
        session.add(
            Worker(
                worker_id="W_OTHER", organization_id="ORG_OTHER",
                display_name="Other", home_site_id="SITE_OTHER",
            )
        )
        session.commit()
        with pytest.raises(ValueError, match="not found in organization"):
            record_disruption_event_idempotent(
                session,
                organization_id=data["organization_id"],
                event_id="EVT_CROSS_ORG",
                worker_id="W_OTHER",
                task_id=data["tasks"][0]["task_id"],
                original_assignment_id="ASG_X",
                disruption_start="08:00",
                disruption_end="09:00",
                reason_code="CAQM_BAN",
                actual_lost_work_minutes=30,
                estimated_income_gap_paise=5000,
            )

        # Fabricated evidence reference must be rejected
        with pytest.raises(ValueError, match="Unverified or missing confirmation evidence"):
            transition_disruption_event(
                session, organization_id=data["organization_id"], event_id="EVT_1", target_status="confirmed", evidence_reference="FABRICATED_DOC"
            )

        session.add(
            RegulatoryDocument(
                document_id="DOC_1", authority="CAQM", document_title="Order",
                document_number="1", issued_at="2026-12-08", effective_from="2026-12-08",
                jurisdiction_id="DELHI_NCR", official_url="https://caqm.nic.in/o.pdf",
                document_hash="h_doc_1", retrieved_at=now, verification_status="verified",
            )
        )
        session.commit()

        e_conf = transition_disruption_event(
            session, organization_id=data["organization_id"], event_id="EVT_1", target_status="confirmed", evidence_reference="DOC_1"
        )
        assert e_conf.confirmed_evidence_ref == "DOC_1"

        with pytest.raises(ValueError, match="realized_income_gap_paise is required"):
            transition_disruption_event(
                session, organization_id=data["organization_id"], event_id="EVT_1", target_status="resolved", evidence_reference=ws_res["plan_id"]
            )

        with pytest.raises(ValueError, match="Unverified or missing resolution evidence"):
            transition_disruption_event(
                session, organization_id=data["organization_id"], event_id="EVT_1", target_status="resolved",
                evidence_reference="FABRICATED_PAY", realized_income_gap_paise=7500,
            )

        e_res = transition_disruption_event(
            session,
            organization_id=data["organization_id"],
            event_id="EVT_1",
            target_status="resolved",
            evidence_reference=ws_res["plan_id"],
            realized_income_gap_paise=7500,
        )
        assert e_res.resolved_evidence_ref == ws_res["plan_id"]
        assert e_res.realized_income_gap_paise == 7500
        assert e_res.estimated_income_gap_paise == 10000


def test_backlog_individual_dates_and_verified_execution_only(tmp_path: Path) -> None:
    """Verify individual task scheduled_date in 7-day window and TaskExecution-only completion."""
    horizon = date(2026, 12, 8)
    with pytest.raises(ValueError, match="outside 7-day"):
        filter_ready_seven_day_backlog(
            [{"task_id": "T1", "scheduled_date": "2026-12-15", "original_demand_minutes": 60, "backlog_ready": True, "regulatory_eligible": True}],
            horizon_start_date=horizon,
        )

    ready = filter_ready_seven_day_backlog(
        [{"task_id": "T1", "scheduled_date": "2026-12-14", "original_demand_minutes": 60, "backlog_ready": True, "regulatory_eligible": True}],
        horizon_start_date=horizon,
    )
    assert [t["task_id"] for t in ready] == ["T1"]

    data, _ = fixture()
    db_file = tmp_path / "b05_bl.db"
    _upgrade_fresh_db(db_file)
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    SessionLocal = create_session_factory(engine)
    now = datetime.now(timezone.utc)

    with SessionLocal() as session:
        _seed_b04_db(session, data, now)
        org = data["organization_id"]
        tid = data["tasks"][0]["task_id"]
        wid = data["workers"][0]["worker_id"]

        # Missing scheduled_date / original_demand_minutes must be rejected (no silent duration fallback)
        with pytest.raises(ValueError, match="missing explicit ISO"):
            get_backlog_summary(session, organization_id=org, horizon_start_date=horizon)

        for task_row in session.scalars(select(Task).where(Task.organization_id == org)).all():
            task_row.scheduled_date = "2026-12-08"
        session.commit()
        with pytest.raises(ValueError, match="explicit positive integer original_demand_minutes"):
            get_backlog_summary(session, organization_id=org, horizon_start_date=horizon)

        for task_row in session.scalars(select(Task).where(Task.organization_id == org)).all():
            task_row.original_demand_minutes = task_row.duration_minutes
        session.commit()

        orig = get_backlog_summary(session, organization_id=org, horizon_start_date=horizon)
        assert apply_proposed_schedule_to_backlog(session, organization_id=org, horizon_start_date=horizon) == orig

        # Unverified TaskExecution must be rejected
        session.add(
            TaskExecution(
                execution_id="EX_PEND", organization_id=org, task_id=tid, worker_id=wid,
                executed_date="2026-12-08", executed_minutes=30, verification_status="pending",
            )
        )
        session.commit()
        with pytest.raises(ValueError, match="Verified TaskExecution"):
            record_task_completion(
                session, organization_id=org, task_id=tid, execution_id="EX_PEND", horizon_start_date=horizon
            )

        # Partial verified TaskExecution (15/30 min) -> in_progress & conserved
        session.add(
            TaskExecution(
                execution_id="EX_VER_1", organization_id=org, task_id=tid, worker_id=wid,
                executed_date="2026-12-08", executed_minutes=15, verification_status="verified",
            )
        )
        session.commit()
        t_partial = record_task_completion(
            session, organization_id=org, task_id=tid, execution_id="EX_VER_1", horizon_start_date=horizon
        )
        assert t_partial.status == "in_progress"
        # Replay-safe partial consumption: replaying same execution_id must not double-count
        t_replay = record_task_completion(
            session, organization_id=org, task_id=tid, execution_id="EX_VER_1", horizon_start_date=horizon
        )
        assert t_replay.status == "in_progress"
        mid = get_backlog_summary(
            session,
            organization_id=org,
            horizon_start_date=horizon,
            original_demand_minutes=orig["total_legitimate_minutes"],
        )
        assert mid["completed_minutes"] == 15
        assert mid["remaining_minutes"] == orig["total_legitimate_minutes"] - 15

        # Remaining 15 min -> completed & conserved
        session.add(
            TaskExecution(
                execution_id="EX_VER_2", organization_id=org, task_id=tid, worker_id=wid,
                executed_date="2026-12-09", executed_minutes=15, verification_status="verified",
            )
        )
        session.commit()
        t_done = record_task_completion(
            session, organization_id=org, task_id=tid, execution_id="EX_VER_2", horizon_start_date=horizon
        )
        assert t_done.status == "completed"
        session.commit()
        # Duplicate consumption after completion must be rejected (H36)
        with pytest.raises(ValueError, match="already completed"):
            record_task_completion(
                session, organization_id=org, task_id=tid, execution_id="EX_VER_2", horizon_start_date=horizon
            )
        after = get_backlog_summary(
            session,
            organization_id=org,
            horizon_start_date=horizon,
            original_demand_minutes=orig["total_legitimate_minutes"],
        )
        assert after["completed_minutes"] == 30


def test_non_hourly_wageshield_persistence(tmp_path: Path) -> None:
    """Verify authorized non-hourly pay policies (salaried) persist through WageShield without hourly-only rejection."""
    from smogshift.solver.contracts import PayPolicy, SolverPolicy, WorkerPolicy

    data, base_policy = fixture()
    data["forecast_reference"] = "F1"
    data["scenario_set_version"] = "SS1"
    _, solver_policy = make_request(data, base_policy, mode="robust").materialize()
    data["workers"][0]["pay_type"] = "salaried"
    data["workers"][0]["hourly_rate_paise"] = None
    sal_workers = tuple(
        w.model_copy(
            update={
                "pay": w.pay.model_copy(
                    update={
                        "mode": "authorized",
                        "value": PayPolicy(
                            formula="salaried",
                            payable_states=("on_task",),
                            rounding="floor",
                            additive_allowance_paise=0,
                            allowance_evidence="NONE",
                            salaried_attributable_paise=40000,
                        ),
                    }
                )
            }
        )
        if idx == 0
        else w
        for idx, w in enumerate(solver_policy.workers)
    )
    sal_policy = solver_policy.model_copy(update={"workers": sal_workers})
    req = make_request(data, sal_policy.model_dump(), mode="robust")
    target = Target(b_paise=0, u_slots=1, t_score=1)
    candidate, _ = solve_target(req, target)
    assert candidate is not None

    db_file = tmp_path / "b05_non_hourly.db"
    _upgrade_fresh_db(db_file)
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    SessionLocal = create_session_factory(engine)
    now = datetime.now(timezone.utc)

    with SessionLocal() as session:
        sc_map = _seed_b04_db(session, data, now)
        ws_res = compute_and_read_wageshield_projections(
            session,
            organization_id=data["organization_id"],
            run_id="RUN_SAL",
            forecast_snapshot_id="F1",
            scenario_set_id="SS1",
            scenario_ids_by_name=sc_map,
            request=req,
            target=target,
            candidate_or_validated=candidate,
        )
        assert len(ws_res["projections"]) == len(data["workers"])
        assert ws_res["ratios"]["bpr_pct"] is not None


def test_t01_backlog_filter_exclusions_and_explicit_demand() -> None:
    """T01: exclude completed/cancelled/deferred/unready/zero-remaining tasks; validate flags & positive int demand."""
    horizon = date(2026, 12, 8)
    candidates = [
        {
            "task_id": "T_READY",
            "scheduled_date": "2026-12-08",
            "original_demand_minutes": 60,
            "status": "pending",
            "backlog_ready": True,
            "regulatory_eligible": True,
        },
        {
            "task_id": "T_COMPLETED",
            "scheduled_date": "2026-12-09",
            "original_demand_minutes": 60,
            "status": "completed",
            "backlog_ready": True,
            "regulatory_eligible": True,
        },
        {
            "task_id": "T_CANCELLED",
            "scheduled_date": "2026-12-09",
            "original_demand_minutes": 60,
            "status": "cancelled",
            "backlog_ready": True,
            "regulatory_eligible": True,
        },
        {
            "task_id": "T_DEFERRED",
            "scheduled_date": "2026-12-10",
            "original_demand_minutes": 60,
            "status": "deferred",
            "backlog_ready": True,
            "regulatory_eligible": True,
        },
        {
            "task_id": "T_UNREADY",
            "scheduled_date": "2026-12-10",
            "original_demand_minutes": 60,
            "status": "pending",
            "backlog_ready": False,
            "regulatory_eligible": True,
        },
        {
            "task_id": "T_ZERO_REM",
            "scheduled_date": "2026-12-11",
            "original_demand_minutes": 60,
            "verified_executed_minutes": 60,
            "status": "in_progress",
            "backlog_ready": True,
            "regulatory_eligible": True,
        },
    ]
    ready = filter_ready_seven_day_backlog(candidates, horizon_start_date=horizon)
    assert [t["task_id"] for t in ready] == ["T_READY"]

    for bad_demand in (None, 0, -30, True, 30.0):
        with pytest.raises(ValueError, match="explicit positive integer original_demand_minutes"):
            filter_ready_seven_day_backlog(
                [
                    {
                        "task_id": "T_BAD",
                        "scheduled_date": "2026-12-08",
                        "original_demand_minutes": bad_demand,
                        "backlog_ready": True,
                        "regulatory_eligible": True,
                    }
                ],
                horizon_start_date=horizon,
            )

    for bad_flag in (None, 1, "yes"):
        with pytest.raises(ValueError, match="explicit boolean backlog_ready"):
            filter_ready_seven_day_backlog(
                [
                    {
                        "task_id": "T_BAD_FLAG",
                        "scheduled_date": "2026-12-08",
                        "original_demand_minutes": 30,
                        "backlog_ready": bad_flag,
                        "regulatory_eligible": True,
                    }
                ],
                horizon_start_date=horizon,
            )


def test_t01_backlog_crew_minutes_and_ambiguous_evidence_rejected(tmp_path: Path) -> None:
    """T01: prevent crew-minute double-counting; reject aggregate worker-minutes alone and invalid transitions."""
    horizon = date(2026, 12, 8)
    data, _ = fixture()
    db_file = tmp_path / "b05_t01_crew.db"
    _upgrade_fresh_db(db_file)
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    SessionLocal = create_session_factory(engine)
    now = datetime.now(timezone.utc)

    with SessionLocal() as session:
        _seed_b04_db(session, data, now)
        org = data["organization_id"]
        tid_crew = data["tasks"][0]["task_id"]
        tid_other = data["tasks"][1]["task_id"]
        w1 = data["workers"][0]["worker_id"]
        w2 = data["workers"][1]["worker_id"]

        t_crew = session.scalars(select(Task).where(Task.task_id == tid_crew)).one()
        t_crew.required_workers = 2
        t_crew.scheduled_date = "2026-12-08"
        t_crew.original_demand_minutes = 30

        t_other = session.scalars(select(Task).where(Task.task_id == tid_other)).one()
        t_other.scheduled_date = "2026-12-08"
        t_other.original_demand_minutes = 30
        t_other.status = "cancelled"
        session.commit()

        summary_initial = get_backlog_summary(session, organization_id=org, horizon_start_date=horizon)
        assert summary_initial["total_legitimate_minutes"] == 30
        assert summary_initial["remaining_minutes"] == 30

        session.add(
            TaskExecution(
                execution_id="EX_CANC",
                organization_id=org,
                task_id=tid_other,
                worker_id=w1,
                executed_date="2026-12-08",
                executed_minutes=30,
                verification_status="verified",
            )
        )
        session.commit()
        with pytest.raises(ValueError, match="non-completable status"):
            record_task_completion(
                session, organization_id=org, task_id=tid_other, execution_id="EX_CANC", horizon_start_date=horizon
            )
        session.delete(session.get(TaskExecution, "EX_CANC"))
        session.commit()

        session.add_all(
            [
                TaskExecution(
                    execution_id="EX_W1",
                    organization_id=org,
                    task_id=tid_crew,
                    worker_id=w1,
                    executed_date="2026-12-08",
                    executed_minutes=30,
                    verification_status="verified",
                ),
                TaskExecution(
                    execution_id="EX_W2",
                    organization_id=org,
                    task_id=tid_crew,
                    worker_id=w2,
                    executed_date="2026-12-08",
                    executed_minutes=30,
                    verification_status="verified",
                ),
            ]
        )
        session.commit()
        with pytest.raises(ValueError, match="cannot infer completed task duration from aggregate worker-minutes"):
            get_backlog_summary(session, organization_id=org, horizon_start_date=horizon)
        with pytest.raises(ValueError, match="cannot infer completed task duration from aggregate worker-minutes"):
            record_task_completion(
                session, organization_id=org, task_id=tid_crew, execution_id="EX_W1", horizon_start_date=horizon
            )

        s1 = WorkerSlotExecution(
            slot_exec_id="SE_W1",
            organization_id=org,
            worker_id=w1,
            executed_date="2026-12-08",
            slot_index=0,
            activity_state="on_task",
            location_zone_id="A",
            task_id=tid_crew,
            realized_exposure_scaled=10,
            earned_pay_paise=50,
        )
        s2_bad = WorkerSlotExecution(
            slot_exec_id="SE_W2",
            organization_id=org,
            worker_id=w2,
            executed_date="2026-12-08",
            slot_index=1,
            activity_state="on_task",
            location_zone_id="A",
            task_id=tid_crew,
            realized_exposure_scaled=10,
            earned_pay_paise=50,
        )
        session.add_all([s1, s2_bad])
        session.commit()
        with pytest.raises(ValueError, match="Insufficient or over-staffed crew execution evidence"):
            get_backlog_summary(session, organization_id=org, horizon_start_date=horizon)

        s2_bad.slot_index = 0
        session.commit()
        t_done = record_task_completion(
            session, organization_id=org, task_id=tid_crew, execution_id="EX_W1", horizon_start_date=horizon
        )
        assert t_done.status == "completed"
        session.commit()
        summary_done = get_backlog_summary(
            session, organization_id=org, horizon_start_date=horizon, original_demand_minutes=30
        )
        assert summary_done == {
            "completed_minutes": 30,
            "remaining_minutes": 0,
            "deferred_minutes": 0,
            "total_legitimate_minutes": 30,
        }


def test_t01_mixed_dates_rolling_window_and_caller_txn_ownership(tmp_path: Path) -> None:
    """T01: out-of-window tasks do not invalidate window; rolling window preserves cumulative execution; caller owns txn."""
    day1 = date(2026, 12, 8)
    day2 = day1 + timedelta(days=1)
    data, _ = fixture()
    db_file = tmp_path / "b05_t01_rolling.db"
    _upgrade_fresh_db(db_file)
    engine = create_sqlite_engine(f"sqlite:///{db_file}")
    SessionLocal = create_session_factory(engine)
    now = datetime.now(timezone.utc)

    with SessionLocal() as session:
        _seed_b04_db(session, data, now)
        org = data["organization_id"]
        site = data["site_id"]
        zone = data["zones"][0]["zone_id"]
        w1 = data["workers"][0]["worker_id"]
        tid_rolling = data["tasks"][0]["task_id"]
        tid_day1_only = data["tasks"][1]["task_id"]

        t_roll = session.scalars(select(Task).where(Task.task_id == tid_rolling)).one()
        t_roll.scheduled_date = "2026-12-09"
        t_roll.original_demand_minutes = 30

        t_d1 = session.scalars(select(Task).where(Task.task_id == tid_day1_only)).one()
        t_d1.scheduled_date = "2026-12-08"
        t_d1.original_demand_minutes = 30

        # Add unrelated historical and future tasks outside [2026-12-08, 2026-12-15]
        session.add_all(
            [
                Task(
                    task_id="T_HIST",
                    organization_id=org,
                    site_id=site,
                    zone_id=zone,
                    task_name="Historical",
                    task_category="general",
                    duration_minutes=30,
                    required_workers=1,
                    scheduled_date="2026-12-01",
                    original_demand_minutes=30,
                    status="completed",
                ),
                Task(
                    task_id="T_FUTURE",
                    organization_id=org,
                    site_id=site,
                    zone_id=zone,
                    task_name="Future",
                    task_category="general",
                    duration_minutes=45,
                    required_workers=1,
                    scheduled_date="2026-12-20",
                    original_demand_minutes=45,
                    status="pending",
                ),
            ]
        )
        session.commit()

        # Day 1 window includes T_ROLL (30) + T_D1 (30), ignores T_HIST and T_FUTURE
        s_day1 = get_backlog_summary(
            session, organization_id=org, horizon_start_date=day1, original_demand_minutes=60
        )
        assert s_day1 == {
            "completed_minutes": 0,
            "remaining_minutes": 60,
            "deferred_minutes": 0,
            "total_legitimate_minutes": 60,
        }

        # Partial verified execution on Day 1 (15/30 min) for T_ROLL
        session.add(
            TaskExecution(
                execution_id="EX_ROLL_1",
                organization_id=org,
                task_id=tid_rolling,
                worker_id=w1,
                executed_date="2026-12-08",
                executed_minutes=15,
                verification_status="verified",
            )
        )
        session.commit()

        # Caller-controlled transaction ownership: rollback reverts status change from record_task_completion
        t_prog = record_task_completion(
            session, organization_id=org, task_id=tid_rolling, execution_id="EX_ROLL_1", horizon_start_date=day1
        )
        assert t_prog.status == "in_progress"
        session.rollback()
        assert session.get(Task, tid_rolling).status == "pending"

        # Now commit Day 1 partial completion
        t_prog = record_task_completion(
            session, organization_id=org, task_id=tid_rolling, execution_id="EX_ROLL_1", horizon_start_date=day1
        )
        assert t_prog.status == "in_progress"
        session.commit()

        # Roll planning window forward to Day 2 (2026-12-09 .. 2026-12-15):
        # Unresolved T_D1 carries forward; T_ROLL preserves Day 1 completed minutes.
        s_day2_before = get_backlog_summary(
            session, organization_id=org, horizon_start_date=day2, original_demand_minutes=60
        )
        assert s_day2_before == {
            "completed_minutes": 15,
            "remaining_minutes": 45,
            "deferred_minutes": 0,
            "total_legitimate_minutes": 60,
        }

        # Complete remaining 15 min on Day 2 -> cumulative 30/30 -> completed
        session.add(
            TaskExecution(
                execution_id="EX_ROLL_2",
                organization_id=org,
                task_id=tid_rolling,
                worker_id=w1,
                executed_date="2026-12-09",
                executed_minutes=15,
                verification_status="verified",
            )
        )
        session.commit()
        t_final = record_task_completion(
            session, organization_id=org, task_id=tid_rolling, execution_id="EX_ROLL_2", horizon_start_date=day2
        )
        assert t_final.status == "completed"
        session.commit()
        s_day2_after = get_backlog_summary(
            session, organization_id=org, horizon_start_date=day2, original_demand_minutes=60
        )
        assert s_day2_after == {
            "completed_minutes": 30,
            "remaining_minutes": 30,
            "deferred_minutes": 0,
            "total_legitimate_minutes": 60,
        }
